from __future__ import annotations

from sqlalchemy import text

from db.session import get_db


def create_workflow(
    *,
    workflow_id: str,
    workflow_name: str,
    owner_id: str,
    s3_location: str,
    description: str | None,
) -> None:
    with get_db() as session:
        session.execute(
            text(
                """
                INSERT INTO workflows (
                    workflow_id,
                    workflow_name,
                    owner_id,
                    s3_location,
                    description
                )
                VALUES (:workflow_id, :workflow_name, :owner_id, :s3_location, :description)
                """
            ),
            {
                "workflow_id": workflow_id,
                "workflow_name": workflow_name,
                "owner_id": owner_id,
                "s3_location": s3_location,
                "description": description,
            },
        )


def get_workflow_by_id(workflow_id: str) -> tuple[str, str, str] | None:
    with get_db() as session:
        row = session.execute(
            text(
                """
                SELECT workflow_name, owner_id, s3_location
                FROM workflows
                WHERE workflow_id = :workflow_id
                """
            )
            ,
            {"workflow_id": workflow_id},
        ).first()
    if not row:
        return None
    return row[0], row[1], row[2]
