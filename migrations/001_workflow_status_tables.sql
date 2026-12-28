-- Workflow status tables for PostgreSQL
-- Run this against your Postgres database to create workflow_runs and workflow_run_nodes.
-- See .cursor/plans/postgres_workflow_status_tables_*.plan.md for schema documentation.

CREATE TABLE workflow_runs (
    workflow_id   VARCHAR(255) NOT NULL,
    run_id        VARCHAR(64)  NOT NULL,
    status        VARCHAR(32)  NOT NULL,
    started_at    TIMESTAMPTZ   NOT NULL,
    completed_at  TIMESTAMPTZ   NULL,
    owner_id      VARCHAR(255)  NULL,
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (workflow_id, run_id)
);

CREATE INDEX idx_workflow_runs_workflow_started
    ON workflow_runs (workflow_id, started_at DESC);

CREATE INDEX idx_workflow_runs_owner
    ON workflow_runs (owner_id, workflow_id, started_at DESC);

CREATE TABLE workflow_run_nodes (
    workflow_id   VARCHAR(255) NOT NULL,
    run_id        VARCHAR(64)  NOT NULL,
    node_id       VARCHAR(255) NOT NULL,
    status        VARCHAR(32)  NOT NULL,
    started_at    TIMESTAMPTZ   NULL,
    completed_at  TIMESTAMPTZ   NULL,
    error_message TEXT         NULL,
    output_ref    VARCHAR(512) NULL,
    output_text   TEXT         NULL,
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (workflow_id, run_id, node_id),
    FOREIGN KEY (workflow_id, run_id)
        REFERENCES workflow_runs (workflow_id, run_id) ON DELETE CASCADE
);

CREATE INDEX idx_workflow_run_nodes_run
    ON workflow_run_nodes (workflow_id, run_id);
