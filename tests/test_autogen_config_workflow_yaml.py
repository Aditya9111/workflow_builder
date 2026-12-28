from __future__ import annotations

from pathlib import Path

from parser.yaml_parser import parse_workflow, topological_sort


def test_sample_autogen_config_workflow_parses_and_wires() -> None:
    root = Path(__file__).resolve().parents[1]
    wf = parse_workflow(root / "sample_yaml" / "sample_autogen_ingestion_configs.yaml")

    assert wf.workflow.workflow_id == "workflow_autogen_ingestion_configs_001"
    node_ids = {n.id for n in wf.workflow.nodes}
    assert "inputNode-source-data" in node_ids
    assert "customCodeNode-profile-builder" in node_ids
    assert "agentNode-schema-generator" in node_ids
    assert "agentNode-config-validator" in node_ids
    assert "outputFileNode-manifest" in node_ids

    ordered, _nodes_by_id = topological_sort(wf.workflow.nodes, wf.workflow.edges)
    by_id = {s["node_id"]: s for s in ordered}

    validator_upstream = set(by_id["agentNode-config-validator"]["upstream_ids"])
    assert validator_upstream == {
        "agentNode-schema-generator",
        "agentNode-expected-fields-generator",
        "agentNode-dq-checks-generator",
        "agentNode-dq-rules-generator",
    }

    manifest_upstream = by_id["outputFileNode-manifest"]["upstream_ids"]
    assert manifest_upstream == ["agentNode-config-validator"]
    assert by_id["customCodeNode-profile-builder"]["upstream_ids"] == ["inputNode-source-data"]
    assert by_id["agentNode-schema-generator"]["upstream_ids"] == ["customCodeNode-profile-builder"]

