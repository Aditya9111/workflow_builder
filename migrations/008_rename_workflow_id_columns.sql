-- Upgrade existing databases: rename workflows.id -> workflow_id,
-- and workflow_uuid -> workflow_id on run-linked tables.
-- Apply once. For a fresh DB, prefer migrations/000_final_schema.sql instead.

BEGIN;

ALTER TABLE workflows RENAME COLUMN id TO workflow_id;

ALTER TABLE workflow_runs RENAME COLUMN workflow_uuid TO workflow_id;
ALTER TABLE workflow_run_nodes RENAME COLUMN workflow_uuid TO workflow_id;
ALTER TABLE workflow_artifact_usages RENAME COLUMN workflow_uuid TO workflow_id;
ALTER TABLE workflow_rag_collection_usages RENAME COLUMN workflow_uuid TO workflow_id;

COMMIT;
