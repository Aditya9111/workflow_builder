from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from models.workflow_schema import GenericInputData, NodeConfig
from nodes.csv_input import InputNodeExecutor


def _make_node(data: Dict[str, Any]) -> NodeConfig:
    return NodeConfig(
        id="test-node",
        type="inputNode",
        data=data,
    )


async def test_legacy_local_csv(tmp_path: Path, monkeypatch: Any) -> None:
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("a,b\n1,2\n", encoding="utf-8")

    node = _make_node(
        {
            "csvInputData": {
                "inputType": "local",
                "local_path": str(csv_path),
            }
        }
    )

    executor = InputNodeExecutor()
    out = await executor.execute(node, {})
    assert "a,b" in out
    assert "1,2" in out


async def test_generic_local_text(tmp_path: Path) -> None:
    txt_path = tmp_path / "data.txt"
    txt_path.write_text("hello world", encoding="utf-8")

    node = _make_node(
        {
            "inputData": {
                "format": "text",
                "sourceType": "local",
                "local_path": str(txt_path),
            }
        }
    )

    executor = InputNodeExecutor()
    out = await executor.execute(node, {})
    assert out == "hello world"


async def test_generic_local_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("x,y\n3,4\n", encoding="utf-8")

    node = _make_node(
        {
            "inputData": {
                "format": "csv",
                "sourceType": "local",
                "local_path": str(csv_path),
            }
        }
    )

    executor = InputNodeExecutor()
    out = await executor.execute(node, {})
    assert "x,y" in out
    assert "3,4" in out



