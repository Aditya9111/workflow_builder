from __future__ import annotations

import logging
from typing import Dict

from config import get_settings
from db.repos.rag_repo import upsert_rag_collection_usage
from models.workflow_schema import NodeConfig
from vector_client import ingest_texts

from . import register_node
from .base import BaseNodeExecutor
from .rag_corpus import iter_corpus_documents

logger = logging.getLogger(__name__)


def _chunk_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        chunks.append(text[start:end])
        if end == length:
            break
        start = max(0, end - chunk_overlap)
    return chunks


@register_node("ragIngestNode")
class RagIngestNodeExecutor(BaseNodeExecutor):
    """Ingest upstream text into a vector store collection for later retrieval."""

    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: Dict[str, str],
    ) -> str:
        cfg = node.ragIngestConfig
        if cfg is None:
            raise ValueError(f"ragIngestNode {node.id}: missing ragIngestConfig")

        corpus_mode = (cfg.corpusMode or "upstream_only").strip().lower()
        collection = cfg.collection or "default"
        chunk_size = cfg.chunkSize or 1000
        chunk_overlap = cfg.chunkOverlap or 200

        if corpus_mode == "upstream_only" and not upstream_outputs:
            raise ValueError(f"ragIngestNode {node.id}: no upstream text to ingest")

        texts: list[str] = []
        metadatas: list[dict] = []
        docs: list[tuple[str, str, str, dict]] = []

        if corpus_mode == "upstream_only":
            for src_id, text in upstream_outputs.items():
                docs.append((src_id, f"upstream/{src_id}.txt", text, {"source_kind": "upstream"}))
        else:
            settings = get_settings()
            corpus_docs = iter_corpus_documents(
                settings=settings,
                corpus_mode=corpus_mode,
                corpus_path=cfg.corpusPath,
                corpus_s3_path=cfg.corpusS3Path,
                include_extensions=cfg.includeExtensions,
                exclude_globs=cfg.excludeGlobs,
                max_file_bytes=cfg.maxFileBytes,
                max_total_bytes=cfg.maxTotalBytes,
                max_files=cfg.maxFiles,
                text_encoding=cfg.textEncoding,
                strip_bom=cfg.stripBom,
            )
            for doc in corpus_docs:
                docs.append(("corpus", doc.source_path, doc.text, {"source_kind": "corpus", **doc.metadata}))
            # Optional merge of live upstream context in corpus modes.
            for src_id, text in upstream_outputs.items():
                docs.append((src_id, f"upstream/{src_id}.txt", text, {"source_kind": "upstream"}))

        if not docs:
            raise ValueError(f"ragIngestNode {node.id}: no ingestible text found")

        for src_id, source_path, text, extra_meta in docs:
            chunks = _chunk_text(text, chunk_size, chunk_overlap)
            total_chunks = len(chunks)
            for i, chunk in enumerate(chunks):
                texts.append(chunk)
                md = {
                    "workflow_node_id": node.id,
                    "source_node_id": src_id,
                    "source_path": source_path,
                    "corpus_mode": corpus_mode,
                    "chunk_index": i,
                    "total_chunks": total_chunks,
                    "collection": collection,
                }
                md.update(extra_meta or {})
                md.update(cfg.metadata or {})
                metadatas.append(md)

        await ingest_texts(collection=collection, texts=texts, metadatas=metadatas)

        # Best-effort: record collection usage only when run status is in Postgres.
        settings = get_settings()
        workflow_id = getattr(node, "workflow_id", None)
        run_id = getattr(node, "run_id", None)
        if settings.state_backend == "postgres" and settings.database_url and workflow_id and run_id:
            try:
                upsert_rag_collection_usage(
                    workflow_id=workflow_id,
                    run_id=run_id,
                    node_id=node.id,
                    collection=collection,
                    chunks_ingested=len(texts),
                    metadata={
                        "chunk_size": chunk_size,
                        "chunk_overlap": chunk_overlap,
                        "corpus_mode": corpus_mode,
                        "source_doc_count": len(docs),
                        "source_node_count": len(upstream_outputs),
                    },
                )
            except Exception:  # pragma: no cover - best effort telemetry
                logger.exception(
                    "Failed to record RAG collection usage for node %s (collection=%s)",
                    node.id,
                    collection,
                )

        msg = (
            f"ragIngestNode {node.id}: ingested {len(texts)} chunks "
            f"into collection {collection!r}"
        )
        logger.info(msg)
        return msg

