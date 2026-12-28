"""Single place for LLM construction and invocation. Configure via config/env (llm_model_id, openai_api_key)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from config import get_settings
from langchain_core.prompts import ChatPromptTemplate

from llm.usage import LlmUsage, extract_text_from_message_content, usage_from_usage_metadata

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel


def _model_id() -> str:
    settings = get_settings()
    if settings.llm_model_id:
        return settings.llm_model_id
    return f"openai:{settings.openai_model}"


def get_llm() -> BaseChatModel:
    """Build and return the configured chat model. Reads from config (llm_model_id or openai_model)."""
    from langchain.chat_models import init_chat_model

    settings = get_settings()
    model_id = _model_id()
    kwargs: dict = {"temperature": 0}
    if settings.openai_api_key and model_id.strip().lower().startswith("openai:"):
        kwargs["api_key"] = settings.openai_api_key
    return init_chat_model(model_id, **kwargs)


async def ainvoke_chat_with_usage(
    system_prompt: str,
    user_message: str,
) -> tuple[str, LlmUsage]:
    """Run one chat turn; return text and token usage (from AIMessage)."""
    from observability.context import accumulate_llm_usage
    from observability.metrics import inc_llm_tokens
    from observability.tracing import llm_chat_span

    llm = get_llm()
    mid = _model_id()
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_prompt),
            ("human", "{input}"),
        ]
    )
    chain = prompt | llm
    with llm_chat_span(mid):
        msg = await chain.ainvoke({"input": user_message})
    text = extract_text_from_message_content(getattr(msg, "content", ""))
    meta = getattr(msg, "usage_metadata", None)
    usage = usage_from_usage_metadata(meta if isinstance(meta, dict) else None, fallback_model=mid)
    accumulate_llm_usage(usage)
    inc_llm_tokens(usage.model or mid, "input", usage.input_tokens)
    inc_llm_tokens(usage.model or mid, "output", usage.output_tokens)
    return text, usage


async def ainvoke_chat(system_prompt: str, user_message: str) -> str:
    """Run one chat turn with the configured LLM. All LLM calls go through this."""
    text, _ = await ainvoke_chat_with_usage(system_prompt, user_message)
    return text
