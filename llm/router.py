"""Structured LLM routing for agent nodes with ``agentRouterConfig``."""

from __future__ import annotations

import json
import logging
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, ConfigDict, Field

from llm.callbacks import TokenUsageCallbackHandler
from llm.usage import LlmUsage

logger = logging.getLogger(__name__)


class RouterDecision(BaseModel):
    """Structured output for a routing agent."""

    model_config = ConfigDict(extra="forbid")

    branch: Optional[str] = Field(
        None,
        description="Single branch key from the allowed list, or the multi-select token.",
    )
    branches: Optional[list[str]] = Field(
        None,
        description="Multiple branch keys to activate.",
    )


def decision_to_canonical_string(d: RouterDecision) -> str:
    """Serialize router decision to the canonical JSON string stored on the node."""
    if d.branches:
        return json.dumps({"branches": d.branches})
    if d.branch is not None and str(d.branch).strip():
        return json.dumps({"branch": d.branch.strip()})
    raise ValueError("Router model returned empty branch/branches")


async def ainvoke_router_decision_with_usage(
    system_prompt: str,
    user_message: str,
    branches: list[str],
    multi_select_token: str,
) -> tuple[str, LlmUsage]:
    """Structured router call; return canonical JSON + token usage (via callback)."""
    if not branches:
        raise ValueError("ainvoke_router_decision requires a non-empty branches list")

    from llm import get_llm
    from observability.context import accumulate_llm_usage
    from observability.metrics import inc_llm_tokens
    from observability.tracing import llm_chat_span

    llm = get_llm()
    structured_llm = llm.with_structured_output(RouterDecision)

    allowed = ", ".join(branches)
    mst = (multi_select_token or "").strip()
    if mst:
        extra = (
            f"\n\nAllowed route keys: {allowed}. "
            f"To activate every downstream branch, set branch to '{mst}' "
            f"or include multiple keys in branches. "
            f"The token '{mst}' means all branches."
        )
    else:
        extra = f"\n\nAllowed route keys: {allowed}."

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_prompt + extra),
            ("human", "{input}"),
        ]
    )
    chain = prompt | structured_llm
    cb = TokenUsageCallbackHandler()
    mid = getattr(llm, "model_name", None) or str(llm)
    with llm_chat_span(str(mid)):
        decision: RouterDecision = await chain.ainvoke(
            {"input": user_message},
            config={"callbacks": [cb]},
        )
    usage = cb.accumulated
    accumulate_llm_usage(usage)
    inc_llm_tokens(usage.model or str(mid), "input", usage.input_tokens)
    inc_llm_tokens(usage.model or str(mid), "output", usage.output_tokens)
    try:
        return decision_to_canonical_string(decision), usage
    except ValueError:
        logger.exception("Router returned unusable structured output")
        raise


async def ainvoke_router_decision(
    system_prompt: str,
    user_message: str,
    branches: list[str],
    multi_select_token: str,
) -> str:
    """Run one router turn with structured output; returns JSON canonical string."""
    text, _ = await ainvoke_router_decision_with_usage(
        system_prompt,
        user_message,
        branches,
        multi_select_token,
    )
    return text
