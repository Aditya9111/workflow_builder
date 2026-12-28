"""LangChain callbacks to capture token usage when chains hide AIMessage."""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from llm.usage import LlmUsage, usage_from_usage_metadata


class TokenUsageCallbackHandler(BaseCallbackHandler):
    """Accumulate token usage from ``on_llm_end`` (OpenAI-style llm_output)."""

    def __init__(self) -> None:
        self.accumulated = LlmUsage.zero()

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        llm_out = response.llm_output or {}
        tu = llm_out.get("token_usage")
        if isinstance(tu, dict):
            inp = int(tu.get("prompt_tokens") or tu.get("input_tokens") or 0)
            out = int(tu.get("completion_tokens") or tu.get("output_tokens") or 0)
            tot = int(tu.get("total_tokens") or (inp + out))
            model = str(llm_out.get("model_name") or llm_out.get("model") or "")
            self.accumulated += LlmUsage(
                input_tokens=inp,
                output_tokens=out,
                total_tokens=tot,
                model=model,
            )
            return
        # Fallback: sum generation message metadata
        for gen_list in response.generations:
            for gen in gen_list:
                msg = getattr(gen, "message", None)
                if msg is not None:
                    meta = getattr(msg, "usage_metadata", None)
                    if isinstance(meta, dict):
                        self.accumulated += usage_from_usage_metadata(meta)
