"""CLI entry point — parse a workflow YAML and run it directly."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from observability.context import new_trace_id, reset_workflow_obs_context
from observability.metrics import inc_workflow_run
from parser.prompt_validation import collect_agent_prompt_warnings
from parser.yaml_parser import (
    parse_workflow,
    topological_sort,
    validate_workflow_routing,
)
from runner.dag_runner import DagRunner
from storage.state_store import StateStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def run(yaml_path: str) -> None:
    logger.info("Parsing workflow from %s", yaml_path)
    config = parse_workflow(yaml_path)

    wf = config.workflow
    nodes = wf.nodes
    edges = wf.edges

    validate_workflow_routing(nodes, edges)
    for w in collect_agent_prompt_warnings(nodes):
        logger.warning("Prompt quality: %s", w)
    execution_order, nodes_by_id = topological_sort(nodes, edges)
    logger.info(
        "Execution order: %s",
        [step["node_id"] for step in execution_order],
    )

    store = StateStore()
    run_id = store.init_workflow(
        wf.workflow_id,
        [step["node_id"] for step in execution_order],
    )
    logger.info("Run id: %s", run_id)

    trace_id = new_trace_id()
    profile = (wf.guardrailsProfile or "").strip() or None
    inc_workflow_run("started")
    runner = DagRunner()
    try:
        result = await runner.run(
            wf.workflow_id,
            execution_order,
            run_id,
            nodes_by_id,
            trace_id=trace_id,
            owner_id=None,
            guardrails_profile=profile,
        )
        inc_workflow_run("completed")
    except Exception:
        inc_workflow_run("failed")
        raise
    finally:
        reset_workflow_obs_context()

    logger.info("Workflow completed successfully (run_id=%s)", run_id)
    for node_id, output in result.items():
        logger.info("  %s -> %d chars", node_id, len(output))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run a YAML-defined LangChain workflow",
    )
    parser.add_argument(
        "yaml_file",
        help="Path to the workflow YAML definition (e.g. sample.yaml)",
    )
    args = parser.parse_args()

    try:
        asyncio.run(run(args.yaml_file))
    except KeyboardInterrupt:
        logger.info("Interrupted")
        sys.exit(130)


if __name__ == "__main__":
    main()
