from __future__ import annotations

from abc import ABC, abstractmethod

from models.workflow_schema import NodeConfig


class BaseNodeExecutor(ABC):
    """Abstract base for all node executors.

    Subclasses implement ``execute`` which receives the parsed node config
    and a mapping of upstream node outputs keyed by node-id.
    """

    @abstractmethod
    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: dict[str, str],
    ) -> str:
        ...
