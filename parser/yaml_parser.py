from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import yaml

import logging

from models.workflow_schema import EdgeConfig, NodeConfig, WorkflowConfig

logger = logging.getLogger(__name__)


def parse_workflow(yaml_path: str | Path) -> WorkflowConfig:
    """Load a YAML file and return a validated ``WorkflowConfig``."""
    with open(yaml_path, "r", encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh)
    return WorkflowConfig(**raw)


def parse_workflow_from_string(yaml_content: str) -> WorkflowConfig:
    """Parse raw YAML text and return a validated ``WorkflowConfig``."""
    raw: dict[str, Any] = yaml.safe_load(yaml_content)
    return WorkflowConfig(**raw)


def validate_workflow_routing(
    nodes: list[NodeConfig],
    edges: list[EdgeConfig],
) -> None:
    """Log non-fatal warnings for conditional edges vs router configuration."""
    node_map = {n.id: n for n in nodes}
    for edge in edges:
        if not edge.condition:
            continue
        src = node_map.get(edge.source)
        rc = getattr(src, "agentRouterConfig", None) if src else None
        if rc and rc.enabled and rc.branches:
            cond = edge.condition.strip().lower()
            allowed = {b.strip().lower() for b in rc.branches if b.strip()}
            multi = rc.multiSelectToken.strip().lower()
            if multi:
                allowed.add(multi)
            if allowed and cond not in allowed:
                logger.warning(
                    "Edge %s: condition %r is not among router branches %s "
                    "(source=%s). Routing may never match.",
                    edge.id,
                    edge.condition,
                    rc.branches,
                    edge.source,
                )
        else:
            logger.debug(
                "Conditional edge %s -> %s uses legacy substring routing "
                "(source %s has no agentRouterConfig.enabled).",
                edge.source,
                edge.target,
                edge.source,
            )


def topological_sort(
    nodes: list[NodeConfig],
    edges: list[EdgeConfig],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return nodes in execution order using Kahn's algorithm.

    Returns ``(ordered_steps, nodes_by_id)`` where ``nodes_by_id`` maps node id
    to serialized :class:`NodeConfig` for routing / conditional edge evaluation.

    Each entry in ``ordered_steps`` is a dict::

        {
            "node_id": str,
            "node": dict,          # serialised NodeConfig
            "upstream_ids": [str],  # direct predecessors
            "incoming_conditions": [(source_id, condition), ...],  # conditional edges
        }
    """
    node_map: dict[str, NodeConfig] = {n.id: n for n in nodes}
    nodes_by_id: dict[str, dict[str, Any]] = {
        n.id: n.model_dump() for n in nodes
    }

    in_degree: dict[str, int] = {n.id: 0 for n in nodes}
    children: dict[str, list[str]] = defaultdict(list)
    parents: dict[str, list[str]] = defaultdict(list)
    incoming_conditions: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for edge in edges:
        children[edge.source].append(edge.target)
        parents[edge.target].append(edge.source)
        in_degree[edge.target] = in_degree.get(edge.target, 0) + 1
        if edge.condition:
            incoming_conditions[edge.target].append((edge.source, edge.condition))

    queue: deque[str] = deque(
        nid for nid, deg in in_degree.items() if deg == 0
    )
    ordered: list[dict[str, Any]] = []

    while queue:
        nid = queue.popleft()
        ordered.append(
            {
                "node_id": nid,
                "node": node_map[nid].model_dump(),
                "upstream_ids": parents.get(nid, []),
                "incoming_conditions": incoming_conditions.get(nid, []),
            }
        )
        for child in children.get(nid, []):
            in_degree[child] -= 1
            if in_degree[child] == 0:
                queue.append(child)

    if len(ordered) != len(nodes):
        raise ValueError(
            "Cycle detected in workflow edges — cannot determine execution order"
        )

    return ordered, nodes_by_id
