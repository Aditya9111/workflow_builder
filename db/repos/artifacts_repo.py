from __future__ import annotations

from sqlalchemy import text

from db.session import get_db


def insert_code_artifact(
    *,
    artifact_id: str,
    owner_id: str | None,
    filename: str,
    s3_code_key: str,
    s3_metadata_key: str,
    default_function: str | None,
    validated: bool,
    suspicious_imports: str | None,
) -> None:
    with get_db() as session:
        session.execute(
            text(
                """
                INSERT INTO code_artifacts (
                    artifact_id,
                    owner_id,
                    filename,
                    s3_code_key,
                    s3_metadata_key,
                    default_function,
                    validated,
                    suspicious_imports
                )
                VALUES (:artifact_id, :owner_id, :filename, :s3_code_key, :s3_metadata_key, :default_function, :validated, :suspicious_imports)
                """
            )
            ,
            {
                "artifact_id": artifact_id,
                "owner_id": owner_id,
                "filename": filename,
                "s3_code_key": s3_code_key,
                "s3_metadata_key": s3_metadata_key,
                "default_function": default_function,
                "validated": validated,
                "suspicious_imports": suspicious_imports,
            },
        )


def insert_workflow_artifact_usage(
    *,
    workflow_id: str,
    run_id: str,
    node_id: str,
    artifact_id: str,
    function_name: str | None,
) -> None:
    with get_db() as session:
        session.execute(
            text(
                """
                INSERT INTO workflow_artifact_usages (
                    workflow_id,
                    run_id,
                    node_id,
                    artifact_id,
                    owner_id,
                    function_name
                )
                VALUES (
                    :workflow_id,
                    :run_id,
                    :node_id,
                    :artifact_id,
                    (SELECT owner_id FROM workflow_runs
                       WHERE workflow_id = :workflow_id AND run_id = :run_id),
                    :function_name
                )
                """
            )
            ,
            {
                "workflow_id": workflow_id,
                "run_id": run_id,
                "node_id": node_id,
                "artifact_id": artifact_id,
                "function_name": function_name,
            },
        )
