from __future__ import annotations

import logging
from pathlib import Path

import boto3

from config import get_settings
from models.workflow_schema import NodeConfig

from . import register_node
from .base import BaseNodeExecutor

logger = logging.getLogger(__name__)


@register_node("outputFileNode")
class OutputFileNodeExecutor(BaseNodeExecutor):
    """Writes the aggregated upstream output to a local file or S3."""

    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: dict[str, str],
    ) -> str:
        content = "\n\n".join(upstream_outputs.values())

        file_path = ""
        if node.outputFileConfig:
            file_path = node.outputFileConfig.filePath

        if file_path and file_path.startswith("s3://"):
            self._write_s3(file_path, content)
        elif file_path:
            self._write_local(file_path, content)
        else:
            settings = get_settings()
            fallback = Path(settings.local_state_dir) / "output.txt"
            self._write_local(str(fallback), content)

        logger.info("outputFileNode %s wrote %d chars", node.id, len(content))
        return content

    @staticmethod
    def _write_local(path: str, content: str) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        logger.info("Wrote local file: %s", p.resolve())

    @staticmethod
    def _write_s3(s3_path: str, content: str) -> None:
        stripped = s3_path.removeprefix("s3://")
        bucket, _, key = stripped.partition("/")
        settings = get_settings()
        s3 = boto3.client("s3", region_name=settings.aws_region)
        s3.put_object(Bucket=bucket, Key=key, Body=content.encode("utf-8"))
        logger.info("Wrote S3 object: s3://%s/%s", bucket, key)
