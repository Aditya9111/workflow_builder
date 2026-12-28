from __future__ import annotations

import asyncio
import logging
import traceback
from datetime import datetime, timezone
from typing import Any

from guardrails.engine import (
    GuardrailViolation,
    evaluate_combined_input,
    evaluate_node_output,
    merge_guardrails,
)
from llm.usage import LlmUsage
from models.workflow_schema import NodeConfig
from nodes import get_executor
from observability.context import (
    clear_node_context,
    consume_node_llm_usage,
    get_context_prep_meta,
    get_run_context_dict,
    new_trace_id,
    reset_node_llm_accumulator,
    reset_workflow_obs_context,
    set_node_context,
    set_workflow_obs_context,
)
from observability.metrics import inc_guardrail, inc_node_execution, observe_node_duration
from observability.structured_log import workflow_event
from observability.tracing import node_execute_span, record_span_error, workflow_run_span
from .routing import edge_matches, parse_router_output, router_config_from_node_dict
from storage.state_store import StateStore

logger = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_INITIAL_BACKOFF = 5.0
DEFAULT_BACKOFF_MULTIPLIER = 2.0


def _apply_input_guardrails(
    node: NodeConfig,
    upstream_outputs: dict[str, str],
    profile: str | None,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    if node.type != "agentNode":
        return upstream_outputs, []
    gr = merge_guardrails(getattr(node, "guardrails", None), profile)
    if not gr or not gr.input:
        return upstream_outputs, []
    combined = "\n\n".join(upstream_outputs.values())
    res = evaluate_combined_input(combined, gr.input, policy_id=node.id)
    for ev in res.events:
        inc_guardrail(str(ev.get("policy_id", "input")), str(ev.get("action", "unknown")))
    if res.blocked:
        raise GuardrailViolation(
            f"Input guardrail blocked node {node.id}",
            rule_id="input",
        )
    if res.text != combined:
        return {"_workflow_context": res.text}, res.events
    return upstream_outputs, res.events


def _apply_output_guardrails(
    node: NodeConfig,
    text: str,
    profile: str | None,
) -> tuple[str, list[dict[str, Any]]]:
    if node.type != "agentNode":
        return text, []
    gr = merge_guardrails(getattr(node, "guardrails", None), profile)
    if not gr or not gr.output:
        return text, []
    res = evaluate_node_output(text, gr.output, policy_id=node.id)
    for ev in res.events:
        inc_guardrail(str(ev.get("policy_id", "output")), str(ev.get("action", "unknown")))
    if res.blocked:
        raise GuardrailViolation(
            f"Output guardrail blocked node {node.id}",
            rule_id="output",
        )
    return res.text, res.events


def _build_telemetry(
    *,
    node_type: str,
    duration_ms: float,
    llm_usage: LlmUsage,
    guardrail_events: list[dict[str, Any]],
    trace_id: str | None,
    context_sizing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lu: dict[str, Any] | None = None
    if llm_usage.input_tokens or llm_usage.output_tokens or llm_usage.total_tokens:
        lu = llm_usage.to_dict()
    out: dict[str, Any] = {
        "node_type": node_type,
        "duration_ms": round(duration_ms, 2),
        "llm_usage": lu,
        "guardrail_events": guardrail_events,
        "trace_id": trace_id,
    }
    if context_sizing:
        out["context_sizing"] = context_sizing
    return out


class DagRunner:
    """Plain-asyncio DAG runner. Walks the topologically-sorted execution
    order and runs each node in-process with configurable retries.
    """

    def __init__(
        self,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        initial_backoff: float = DEFAULT_INITIAL_BACKOFF,
        backoff_multiplier: float = DEFAULT_BACKOFF_MULTIPLIER,
    ) -> None:
        self._max_attempts = max_attempts
        self._initial_backoff = initial_backoff
        self._backoff_multiplier = backoff_multiplier
        self._cancelled = False

    def cancel(self) -> None:
        """Request cancellation — checked between nodes."""
        self._cancelled = True

    async def run(
        self,
        workflow_id: str,
        execution_order: list[dict[str, Any]],
        run_id: str,
        nodes_by_id: dict[str, dict[str, Any]] | None = None,
        *,
        trace_id: str | None = None,
        owner_id: str | None = None,
        guardrails_profile: str | None = None,
    ) -> dict[str, str]:
        store = StateStore()
        results: dict[str, str] = {}
        tid = trace_id or new_trace_id()
        set_workflow_obs_context(
            workflow_id=workflow_id,
            run_id=run_id,
            trace_id=tid,
            owner_id=owner_id,
        )
        wf_span_ctx = workflow_run_span(workflow_id, run_id, tid)
        try:
            with wf_span_ctx as wf_span:
                for step in execution_order:
                    if self._cancelled:
                        logger.info(
                            "Workflow %s cancelled before node %s",
                            workflow_id,
                            step["node_id"],
                        )
                        store.save_node_status(
                            workflow_id,
                            run_id,
                            step["node_id"],
                            "cancelled",
                            node_type=step["node"].get("type"),
                            telemetry=_build_telemetry(
                                node_type=str(step["node"].get("type", "")),
                                duration_ms=0,
                                llm_usage=LlmUsage.zero(),
                                guardrail_events=[],
                                trace_id=tid,
                            ),
                        )
                        inc_node_execution(str(step["node"].get("type", "unknown")), "cancelled")
                        store.set_run_status(
                            workflow_id,
                            run_id,
                            "cancelled",
                            completed_at=datetime.now(timezone.utc),
                        )
                        break

                    node_id: str = step["node_id"]
                    node = NodeConfig(**step["node"])
                    setattr(node, "workflow_id", workflow_id)
                    setattr(node, "run_id", run_id)
                    upstream_ids: list[str] = step["upstream_ids"]
                    incoming_conditions: list[tuple[str, str]] = step.get(
                        "incoming_conditions", []
                    )

                    if incoming_conditions:
                        skip = False
                        for source_id, condition in incoming_conditions:
                            if source_id not in results:
                                skip = True
                                break
                            source_raw = results[source_id]
                            rc_cfg = None
                            if nodes_by_id:
                                rc_cfg = router_config_from_node_dict(
                                    nodes_by_id.get(source_id)
                                )
                            normalized = parse_router_output(source_raw, rc_cfg)
                            if not edge_matches(normalized, condition, rc_cfg):
                                skip = True
                                break
                        if skip:
                            store.save_node_status(
                                workflow_id,
                                run_id,
                                node_id,
                                "skipped",
                                node_type=node.type,
                                telemetry=_build_telemetry(
                                    node_type=node.type,
                                    duration_ms=0,
                                    llm_usage=LlmUsage.zero(),
                                    guardrail_events=[],
                                    trace_id=tid,
                                ),
                            )
                            inc_node_execution(node.type, "skipped")
                            workflow_event("node_skipped", node_id=node_id, node_type=node.type)
                            continue

                    upstream_outputs = {
                        nid: results[nid] for nid in upstream_ids if nid in results
                    }

                    reset_node_llm_accumulator()
                    set_node_context(node_id=node_id, node_type=node.type)
                    store.save_node_status(
                        workflow_id,
                        run_id,
                        node_id,
                        "running",
                        node_type=node.type,
                    )
                    workflow_event("node_start", node_id=node_id, node_type=node.type)

                    t0 = asyncio.get_event_loop().time()
                    guard_events: list[dict[str, Any]] = []
                    nspan_ctx = node_execute_span(node_id, node.type)
                    nspan: Any = None
                    try:
                        with nspan_ctx as span:
                            nspan = span
                            try:
                                uo, ev_i = _apply_input_guardrails(
                                    node, upstream_outputs, guardrails_profile
                                )
                                guard_events.extend(ev_i)
                                result = await self._execute_with_retry(node, uo)
                                result, ev_o = _apply_output_guardrails(
                                    node, result, guardrails_profile
                                )
                                guard_events.extend(ev_o)
                            except GuardrailViolation as gv:
                                duration_ms = (
                                    asyncio.get_event_loop().time() - t0
                                ) * 1000.0
                                llm_u = consume_node_llm_usage()
                                tel = _build_telemetry(
                                    node_type=node.type,
                                    duration_ms=duration_ms,
                                    llm_usage=llm_u,
                                    guardrail_events=guard_events,
                                    trace_id=tid,
                                    context_sizing=get_context_prep_meta(),
                                )
                                workflow_event(
                                    "guardrail_block",
                                    node_id=node_id,
                                    node_type=node.type,
                                    detail=str(gv),
                                )
                                store.save_node_status(
                                    workflow_id,
                                    run_id,
                                    node_id,
                                    "failed",
                                    str(gv),
                                    node_type=node.type,
                                    telemetry=tel,
                                )
                                inc_node_execution(node.type, "failed")
                                observe_node_duration(node.type, duration_ms / 1000.0)
                                if nspan is not None:
                                    record_span_error(nspan, gv)
                                raise
                        duration_ms = (
                            asyncio.get_event_loop().time() - t0
                        ) * 1000.0
                        llm_u = consume_node_llm_usage()
                        tel = _build_telemetry(
                            node_type=node.type,
                            duration_ms=duration_ms,
                            llm_usage=llm_u,
                            guardrail_events=guard_events,
                            trace_id=tid,
                            context_sizing=get_context_prep_meta(),
                        )
                        store.save_node_status(
                            workflow_id,
                            run_id,
                            node_id,
                            "completed",
                            result,
                            node_type=node.type,
                            telemetry=tel,
                        )
                        results[node_id] = result
                        inc_node_execution(node.type, "completed")
                        observe_node_duration(node.type, duration_ms / 1000.0)
                        workflow_event(
                            "node_end",
                            node_id=node_id,
                            node_type=node.type,
                            duration_ms=round(duration_ms, 2),
                            input_tokens=llm_u.input_tokens,
                            output_tokens=llm_u.output_tokens,
                        )
                        logger.info(
                            "Node %s completed (%d chars)",
                            node_id,
                            len(result),
                        )
                    except GuardrailViolation:
                        raise
                    except Exception as exc:
                        duration_ms = (
                            asyncio.get_event_loop().time() - t0
                        ) * 1000.0
                        llm_u = consume_node_llm_usage()
                        tb = traceback.format_exc()
                        logger.exception("Node %s failed permanently", node_id)
                        tel = _build_telemetry(
                            node_type=node.type,
                            duration_ms=duration_ms,
                            llm_usage=llm_u,
                            guardrail_events=guard_events,
                            trace_id=tid,
                            context_sizing=get_context_prep_meta(),
                        )
                        store.save_node_status(
                            workflow_id,
                            run_id,
                            node_id,
                            "failed",
                            tb,
                            node_type=node.type,
                            telemetry=tel,
                        )
                        inc_node_execution(node.type, "failed")
                        observe_node_duration(node.type, duration_ms / 1000.0)
                        if nspan is not None:
                            record_span_error(nspan, exc)
                        raise
                    finally:
                        clear_node_context()

                if not self._cancelled:
                    store.set_run_status(
                        workflow_id,
                        run_id,
                        "completed",
                        completed_at=datetime.now(timezone.utc),
                    )
                return results
        except Exception:
            store.set_run_status(
                workflow_id,
                run_id,
                "failed",
                completed_at=datetime.now(timezone.utc),
            )
            raise
        finally:
            reset_workflow_obs_context()

    async def _execute_with_retry(
        self,
        node: NodeConfig,
        upstream_outputs: dict[str, str],
    ) -> str:
        executor_cls = get_executor(node.type)
        executor = executor_cls()

        backoff = self._initial_backoff
        last_exc: Exception | None = None

        for attempt in range(1, self._max_attempts + 1):
            try:
                return await executor.execute(node, upstream_outputs)
            except Exception as exc:
                last_exc = exc
                if attempt == self._max_attempts:
                    break
                logger.warning(
                    "Node %s attempt %d/%d failed: %s — retrying in %.1fs",
                    node.id,
                    attempt,
                    self._max_attempts,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff *= self._backoff_multiplier

        raise RuntimeError(
            f"Node {node.id} failed after {self._max_attempts} attempts"
        ) from last_exc
