from __future__ import annotations

import fnmatch
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import boto3


@dataclass
class CorpusDocument:
    source_path: str
    text: str
    metadata: dict[str, Any]


def _normalize_extensions(values: list[str]) -> set[str]:
    out: set[str] = set()
    for raw in values:
        val = (raw or "").strip().lower()
        if not val:
            continue
        if not val.startswith("."):
            val = "." + val
        out.add(val)
    return out


def _matches_excludes(path: str, globs: list[str]) -> bool:
    p = path.replace("\\", "/")
    for pat in globs:
        if fnmatch.fnmatch(p, pat):
            return True
        # Also try matching with a synthetic root prefix so patterns like **/.git/** behave.
        if fnmatch.fnmatch("/" + p, pat):
            return True
    return False


def _is_probably_text(raw: bytes) -> bool:
    if not raw:
        return True
    if b"\x00" in raw:
        return False
    return True


def _decode_text(raw: bytes, encoding: str, strip_bom: bool) -> str:
    text = raw.decode(encoding or "utf-8", errors="replace")
    if strip_bom:
        text = text.lstrip("\ufeff")
    return text


def _safe_zip_member_path(name: str) -> str | None:
    # Force POSIX-style normalization for zip entries.
    p = PurePosixPath(name)
    if p.is_absolute():
        return None
    parts = p.parts
    if any(part in ("..", "") for part in parts):
        return None
    norm = str(p)
    if norm.endswith("/"):
        return None
    return norm


def _parse_s3_uri_or_key(value: str, default_bucket: str) -> tuple[str, str]:
    raw = (value or "").strip()
    if raw.startswith("s3://"):
        body = raw.removeprefix("s3://")
        bucket, _, key = body.partition("/")
        return bucket, key
    return default_bucket, raw


def iter_corpus_documents(
    *,
    settings: Any,
    corpus_mode: str,
    corpus_path: str,
    corpus_s3_path: str,
    include_extensions: list[str],
    exclude_globs: list[str],
    max_file_bytes: int,
    max_total_bytes: int,
    max_files: int,
    text_encoding: str,
    strip_bom: bool,
) -> list[CorpusDocument]:
    mode = (corpus_mode or "upstream_only").strip().lower()
    if mode == "upstream_only":
        return []

    include_exts = _normalize_extensions(include_extensions)
    exclude = list(exclude_globs or [])
    max_file_bytes = int(max_file_bytes or 0)
    max_total_bytes = int(max_total_bytes or 0)
    max_files = int(max_files or 0)
    if max_file_bytes <= 0 or max_total_bytes <= 0 or max_files <= 0:
        raise ValueError("ragIngestConfig maxFileBytes/maxTotalBytes/maxFiles must be > 0")

    docs: list[CorpusDocument] = []
    total_bytes = 0

    def maybe_add(source_path: str, raw: bytes, meta: dict[str, Any] | None = None) -> None:
        nonlocal total_bytes
        if _matches_excludes(source_path, exclude):
            return
        ext = Path(source_path).suffix.lower()
        if include_exts and ext not in include_exts:
            return
        if len(raw) > max_file_bytes:
            return
        if not _is_probably_text(raw):
            return
        projected = total_bytes + len(raw)
        if projected > max_total_bytes:
            raise ValueError("ragIngestNode corpus exceeded maxTotalBytes limit")
        if len(docs) >= max_files:
            raise ValueError("ragIngestNode corpus exceeded maxFiles limit")
        total_bytes = projected
        text = _decode_text(raw, text_encoding, strip_bom)
        if not text.strip():
            return
        docs.append(CorpusDocument(source_path=source_path, text=text, metadata=meta or {}))

    if mode == "local_dir":
        root = Path(corpus_path or "")
        if not root.exists() or not root.is_dir():
            raise ValueError("ragIngestNode local_dir requires corpusPath to an existing directory")
        root_resolved = root.resolve()
        for p in root.rglob("*"):
            if not p.is_file() or p.is_symlink():
                continue
            resolved = p.resolve()
            try:
                rel = resolved.relative_to(root_resolved).as_posix()
            except ValueError:
                continue
            maybe_add(rel, resolved.read_bytes(), {"corpus_mode": mode})
        return docs

    if mode == "local_zip":
        zpath = Path(corpus_path or "")
        if not zpath.exists() or not zpath.is_file():
            raise ValueError("ragIngestNode local_zip requires corpusPath to an existing .zip file")
        with zipfile.ZipFile(zpath, "r") as zf:
            for info in zf.infolist():
                safe_name = _safe_zip_member_path(info.filename)
                if not safe_name:
                    continue
                if info.is_dir():
                    continue
                with zf.open(info, "r") as fh:
                    maybe_add(safe_name, fh.read(max_file_bytes + 1), {"corpus_mode": mode})
        return docs

    bucket, key_or_prefix = _parse_s3_uri_or_key(corpus_s3_path, getattr(settings, "s3_bucket", ""))
    if not bucket:
        raise ValueError("ragIngestNode corpus S3 source requires S3 bucket")
    if not key_or_prefix:
        raise ValueError("ragIngestNode corpus S3 source requires corpusS3Path")
    s3 = boto3.client("s3", region_name=getattr(settings, "aws_region", None))

    if mode == "s3_zip":
        obj = s3.get_object(Bucket=bucket, Key=key_or_prefix)
        raw = obj["Body"].read()
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            for info in zf.infolist():
                safe_name = _safe_zip_member_path(info.filename)
                if not safe_name or info.is_dir():
                    continue
                with zf.open(info, "r") as fh:
                    maybe_add(
                        safe_name,
                        fh.read(max_file_bytes + 1),
                        {"corpus_mode": mode, "archive_uri": f"s3://{bucket}/{key_or_prefix}"},
                    )
        return docs

    if mode == "s3_prefix":
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=key_or_prefix):
            for obj in page.get("Contents", []):
                key = obj.get("Key", "")
                if not key or key.endswith("/"):
                    continue
                if not key.startswith(key_or_prefix):
                    continue
                rel = key[len(key_or_prefix) :].lstrip("/") or key
                response = s3.get_object(Bucket=bucket, Key=key)
                maybe_add(
                    rel,
                    response["Body"].read(max_file_bytes + 1),
                    {"corpus_mode": mode, "s3_key": key},
                )
        return docs

    raise ValueError(
        f"ragIngestNode unsupported corpusMode={corpus_mode!r}. "
        "Use upstream_only, local_zip, local_dir, s3_zip, or s3_prefix."
    )
