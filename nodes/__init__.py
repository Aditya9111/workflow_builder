from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import BaseNodeExecutor

NODE_REGISTRY: dict[str, type[BaseNodeExecutor]] = {}


def register_node(node_type: str):
    """Decorator that registers a node executor class for a given YAML ``type`` string."""

    def decorator(cls: type[BaseNodeExecutor]) -> type[BaseNodeExecutor]:
        NODE_REGISTRY[node_type] = cls
        return cls

    return decorator


def get_executor(node_type: str) -> type[BaseNodeExecutor]:
    """Look up the executor class for *node_type*, raising if unknown."""
    if node_type not in NODE_REGISTRY:
        raise ValueError(
            f"Unknown node type: {node_type!r}. "
            f"Registered types: {list(NODE_REGISTRY)}"
        )
    return NODE_REGISTRY[node_type]


# Import executor modules so their @register_node decorators run.
from . import (  # noqa: E402, F401
    agent_node,
    csv_input,
    custom_code_node,
    output_file,
    rag_ingest_node,
)

__all__ = ["NODE_REGISTRY", "get_executor", "register_node"]
