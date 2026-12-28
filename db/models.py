from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, PrimaryKeyConstraint, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        PrimaryKeyConstraint("workflow_id", "run_id"),
        Index("idx_workflow_runs_workflow_started", "workflow_id", "started_at"),
        Index("idx_workflow_runs_owner", "owner_id", "started_at"),
    )

    workflow_id: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    llm_usage_totals: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class WorkflowRunNode(Base):
    __tablename__ = "workflow_run_nodes"
    __table_args__ = (
        PrimaryKeyConstraint("workflow_id", "run_id", "node_id"),
        ForeignKeyConstraint(
            ["workflow_id", "run_id"],
            ["workflow_runs.workflow_id", "workflow_runs.run_id"],
            ondelete="CASCADE",
        ),
        Index("idx_workflow_run_nodes_run", "workflow_id", "run_id"),
    )

    workflow_id: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str] = mapped_column(String(64))
    node_id: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    node_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    telemetry: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
