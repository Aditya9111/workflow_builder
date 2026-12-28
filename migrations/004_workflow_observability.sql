-- Observability: per-node telemetry (tokens, duration, guardrails) and optional run-level JSON.
-- Apply after 001_workflow_status_tables.sql when using Postgres state backend.

ALTER TABLE workflow_run_nodes
    ADD COLUMN IF NOT EXISTS node_type VARCHAR(128) NULL;

ALTER TABLE workflow_run_nodes
    ADD COLUMN IF NOT EXISTS telemetry JSONB NULL;

ALTER TABLE workflow_runs
    ADD COLUMN IF NOT EXISTS telemetry JSONB NULL;
