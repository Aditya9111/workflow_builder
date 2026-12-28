"""LLM token usage aggregation (normalized across providers)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class LlmUsage:
    """Token counts from one or more chat completion calls."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model: str = ""

    def __iadd__(self, other: LlmUsage) -> LlmUsage:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.total_tokens += other.total_tokens
        if other.model and not self.model:
            self.model = other.model
        elif other.model and self.model and other.model != self.model:
            self.model = f"{self.model},{other.model}"
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens
            or (self.input_tokens + self.output_tokens),
            "model": self.model or None,
        }

    @staticmethod
    def zero() -> LlmUsage:
        return LlmUsage()


def usage_from_usage_metadata(
    meta: dict[str, Any] | None,
    *,
    fallback_model: str = "",
) -> LlmUsage:
    """Build LlmUsage from LangChain ``AIMessage.usage_metadata`` or similar."""
    if not meta:
        return LlmUsage(model=fallback_model)

    inp = int(
        meta.get("input_tokens")
        or meta.get("prompt_tokens")
        or meta.get("input_token_count")
        or 0
    )
    out = int(
        meta.get("output_tokens")
        or meta.get("completion_tokens")
        or meta.get("output_token_count")
        or 0
    )
    tot = int(meta.get("total_tokens") or 0)
    if not tot and (inp or out):
        tot = inp + out
    model = str(meta.get("model_name") or meta.get("model") or fallback_model or "")
    return LlmUsage(
        input_tokens=inp,
        output_tokens=out,
        total_tokens=tot,
        model=model,
    )


def extract_text_from_message_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
            else:
                parts.append(str(block))
        return "".join(parts)
    return str(content) if content is not None else ""
