from __future__ import annotations

import csv
import hashlib
import logging
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any, Dict, Tuple

import boto3

from config import Settings, get_settings
from db.repos.csv_repo import run_postgres_query
from guardrails.sql_postgres import (
    PostgresSqlGuardrailError,
    should_validate_postgres_query,
    validate_postgres_readonly_sql,
)
from models.workflow_schema import NodeConfig
from observability.metrics import inc_guardrail
from observability.structured_log import workflow_event

from . import register_node
from .base import BaseNodeExecutor

logger = logging.getLogger(__name__)


def _sql_fingerprint_preview(sql: str, n: int = 16) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()[:n]


def _parse_s3_path(s3_path: str) -> Tuple[str, str]:
    """Split ``s3://bucket/key`` into (bucket, key)."""
    path = s3_path.removeprefix("s3://")
    bucket, _, key = path.partition("/")
    return bucket, key


@register_node("inputNode")
class InputNodeExecutor(BaseNodeExecutor):
    """Generic input node for CSV, Excel, and text from local, S3, or Postgres.

    Backwards compatible with legacy csvInputData:
    - Legacy config: ``csvInputData.inputType in {\"local\", \"s3\"}`` reads CSV text.
    - New config: ``inputData`` controls ``format`` and ``sourceType``.
    """

    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: Dict[str, str],
    ) -> str:
        settings = get_settings()

        cfg_generic = node.inputData
        postgres_query_policy = "select_only"
        if cfg_generic is not None:
            if isinstance(cfg_generic, dict):
                fmt = cfg_generic.get("format", "csv")
                source_type = cfg_generic.get("sourceType", "s3")
                s3_path = cfg_generic.get("s3_path", "")
                local_path = cfg_generic.get("local_path", "")
                sheet_name = cfg_generic.get("sheetName", "")
                postgres_query = cfg_generic.get("postgres_query", "")
                postgres_query_policy = cfg_generic.get(
                    "postgresQueryPolicy", "select_only"
                )
            else:
                fmt = getattr(cfg_generic, "format", "csv")
                source_type = getattr(cfg_generic, "sourceType", "s3")
                s3_path = getattr(cfg_generic, "s3_path", "")
                local_path = getattr(cfg_generic, "local_path", "")
                sheet_name = getattr(cfg_generic, "sheetName", "")
                postgres_query = getattr(cfg_generic, "postgres_query", "")
                postgres_query_policy = getattr(
                    cfg_generic, "postgresQueryPolicy", "select_only"
                )
        else:
            # Legacy CSV-only behaviour using csvInputData.
            cfg_legacy = node.csvInputData or (node.data or {}).get("csvInputData", {})
            if isinstance(cfg_legacy, dict):
                s3_path = cfg_legacy.get("s3_path", "")
                local_path = cfg_legacy.get("local_path", "")
                input_type = cfg_legacy.get("inputType", "s3")
            else:
                s3_path = cfg_legacy.s3_path
                local_path = cfg_legacy.local_path
                input_type = cfg_legacy.inputType

            fmt = "csv"
            source_type = "local" if input_type == "local" else "s3"
            sheet_name = ""
            postgres_query = ""

        fmt = (fmt or "csv").lower()
        source_type = (source_type or "s3").lower()

        if source_type == "local":
            return self._read_local_file(node.id, fmt, local_path, sheet_name)
        if source_type == "s3":
            return self._read_s3_file(node.id, fmt, s3_path, sheet_name, settings.aws_region, settings.s3_bucket)
        if source_type == "postgres":
            return self._read_postgres(
                node.id,
                fmt,
                postgres_query,
                settings.database_url,
                settings=settings,
                postgres_query_policy=postgres_query_policy,
            )

        raise ValueError(
            f"inputNode {node.id}: unsupported sourceType={source_type!r}. "
            f"Use 'local', 's3', or 'postgres'."
        )

    @staticmethod
    def _read_local_file(node_id: str, fmt: str, local_path: str, sheet_name: str) -> str:
        if not local_path:
            raise ValueError(
                f"inputNode {node_id}: sourceType is 'local' but local_path is empty"
            )

        path = Path(local_path)
        if not path.exists():
            raise FileNotFoundError(
                f"inputNode {node_id}: file not found: {path.resolve()}"
            )

        if fmt == "csv" or fmt == "text":
            text = path.read_text(encoding="utf-8")
            logger.info(
                "Read %d characters from local file: %s",
                len(text),
                path.resolve(),
            )
            return text

        if fmt == "excel":
            try:
                import pandas as pd  # type: ignore
            except ImportError as exc:
                raise ImportError(
                    "inputNode: Excel format requires the 'pandas' and "
                    "'openpyxl' packages. Install them to use format='excel'."
                ) from exc

            df = pd.read_excel(path, sheet_name or None)
            csv_buffer = StringIO()
            df.to_csv(csv_buffer, index=False)
            text = csv_buffer.getvalue()
            logger.info(
                "Read Excel file and converted to CSV-like text from: %s",
                path.resolve(),
            )
            return text

        raise ValueError(
            f"inputNode {node_id}: unsupported format={fmt!r} for local source. "
            f"Use 'csv', 'excel', or 'text'."
        )

    @staticmethod
    def _read_s3_file(
        node_id: str,
        fmt: str,
        s3_path: str,
        sheet_name: str,
        aws_region: str,
        default_bucket: str,
    ) -> str:
        if not s3_path:
            raise ValueError(
                f"inputNode {node_id}: sourceType is 's3' but s3_path is empty"
            )

        bucket, key = _parse_s3_path(s3_path)
        bucket = bucket or default_bucket
        if not bucket:
            raise ValueError(
                f"inputNode {node_id}: no S3 bucket resolved for path {s3_path!r}. "
                f"Set S3_BUCKET or provide an explicit bucket in the s3_path."
            )

        logger.info("Reading %s from s3://%s/%s", fmt, bucket, key)

        s3 = boto3.client("s3", region_name=aws_region)
        response = s3.get_object(Bucket=bucket, Key=key)
        body = response["Body"].read()

        if fmt == "csv" or fmt == "text":
            text = body.decode("utf-8")
            logger.info(
                "Read %d characters from s3://%s/%s",
                len(text),
                bucket,
                key,
            )
            return text

        if fmt == "excel":
            try:
                import pandas as pd  # type: ignore
            except ImportError as exc:
                raise ImportError(
                    "inputNode: Excel format requires the 'pandas' and "
                    "'openpyxl' packages. Install them to use format='excel'."
                ) from exc

            buf = BytesIO(body)
            df = pd.read_excel(buf, sheet_name or None)
            csv_buffer = StringIO()
            df.to_csv(csv_buffer, index=False)
            text = csv_buffer.getvalue()
            logger.info(
                "Read Excel from s3://%s/%s and converted to CSV-like text",
                bucket,
                key,
            )
            return text

        raise ValueError(
            f"inputNode {node_id}: unsupported format={fmt!r} for s3 source. "
            f"Use 'csv', 'excel', or 'text'."
        )

    @staticmethod
    def _read_postgres(
        node_id: str,
        fmt: str,
        postgres_query: str,
        database_url: str,
        *,
        settings: Settings,
        postgres_query_policy: str | None = None,
    ) -> str:
        if not postgres_query:
            raise ValueError(
                f"inputNode {node_id}: sourceType is 'postgres' but postgres_query is empty"
            )
        if not database_url:
            raise ValueError(
                f"inputNode {node_id}: DATABASE_URL is not configured for postgres source"
            )

        if fmt not in {"csv"}:
            raise ValueError(
                f"inputNode {node_id}: format={fmt!r} is not supported for postgres source. "
                f"Use 'csv'."
            )

        if should_validate_postgres_query(
            enforce_select_only_globally=settings.postgres_input_enforce_select_only,
            allow_unsafe_queries=settings.postgres_input_allow_unsafe_queries,
            policy=postgres_query_policy,
        ):
            try:
                validate_postgres_readonly_sql(postgres_query)
            except PostgresSqlGuardrailError as e:
                workflow_event(
                    "postgres_query_rejected",
                    node_id=node_id,
                    sql_sha256=_sql_fingerprint_preview(postgres_query),
                    sql_len=len(postgres_query),
                    detail=str(e),
                )
                inc_guardrail("postgres_select_only", "block")
                raise

        rows, colnames = run_postgres_query(
            query=postgres_query,
            readonly_session=settings.postgres_input_readonly_session,
        )

        output = StringIO()
        writer = csv.writer(output)
        if colnames:
            writer.writerow(colnames)
        writer.writerows(rows)

        text = output.getvalue()
        logger.info(
            "Read %d rows from Postgres for inputNode %s",
            len(rows),
            node_id,
        )
        return text
