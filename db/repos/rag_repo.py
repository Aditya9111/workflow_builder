from __future__ import annotations

from sqlalchemy import text

from db.session import get_db


def upsert_rag_collection_usage(
    *,
    workflow_id: str,
    run_id: str,
    node_id: str,
    collection: str,
    chunks_ingested: int,
    metadata: dict,
) -> None:
    with get_db() as session:
        session.execute(
            text(
                """
                INSERT INTO workflow_rag_collection_usages (
                    workflow_id,
                    run_id,
                    node_id,
                    owner_id,
                    collection,
                    chunks_ingested,
                    metadata_json
                )
                VALUES (
                    :workflow_id,
                    :run_id,
                    :node_id,
                    (SELECT owner_id FROM workflow_runs
                       WHERE workflow_id = :workflow_id AND run_id = :run_id),
                    :collection,
                    :chunks_ingested,
                    :metadata_json
                )
                ON CONFLICT (workflow_id, run_id, node_id, collection)
                DO UPDATE SET
                    owner_id = EXCLUDED.owner_id,
                    chunks_ingested = EXCLUDED.chunks_ingested,
                    metadata_json = EXCLUDED.metadata_json,
                    created_at = now()
                """
            )
            ,
            {
                "workflow_id": workflow_id,
                "run_id": run_id,
                "node_id": node_id,
                "collection": collection,
                "chunks_ingested": chunks_ingested,
                "metadata_json": metadata,
            },
        )
