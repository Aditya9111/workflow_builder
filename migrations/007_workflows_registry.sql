-- Fresh-start UUID-first workflow registry and run/audit schema.
-- This migration intentionally recreates run-linked tables to enforce
-- workflow UUID references from day one.

DROP TABLE IF EXISTS workflow_rag_collection_usages;
DROP TABLE IF EXISTS workflow_artifact_usages;
DROP TABLE IF EXISTS workflow_run_nodes;
DROP TABLE IF EXISTS workflow_runs;
DROP TABLE IF EXISTS workflows;

CREATE TABLE workflows (
    workflow_id    UUID          PRIMARY KEY,
    workflow_name  VARCHAR(255)  NOT NULL,
    owner_id       VARCHAR(255)  NOT NULL,
    s3_location    VARCHAR(1024) NOT NULL,
    description    TEXT          NULL,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    UNIQUE (owner_id, workflow_name)
);

CREATE TABLE workflow_runs (
    workflow_id    UUID          NOT NULL,
    run_id         VARCHAR(64)   NOT NULL,
    status         VARCHAR(32)   NOT NULL,
    started_at     TIMESTAMPTZ   NOT NULL,
    completed_at   TIMESTAMPTZ   NULL,
    owner_id       VARCHAR(255)  NULL,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (workflow_id, run_id),
    FOREIGN KEY (workflow_id)
        REFERENCES workflows (workflow_id) ON DELETE CASCADE
);

CREATE INDEX idx_workflow_runs_workflow_started
    ON workflow_runs (workflow_id, started_at DESC);

CREATE INDEX idx_workflow_runs_owner
    ON workflow_runs (owner_id, started_at DESC);

CREATE TABLE workflow_run_nodes (
    workflow_id    UUID          NOT NULL,
    run_id         VARCHAR(64)   NOT NULL,
    node_id        VARCHAR(255)  NOT NULL,
    status         VARCHAR(32)   NOT NULL,
    started_at     TIMESTAMPTZ   NULL,
    completed_at   TIMESTAMPTZ   NULL,
    error_message  TEXT          NULL,
    output_ref     VARCHAR(512)  NULL,
    output_text    TEXT          NULL,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    node_type      VARCHAR(128)  NULL,
    telemetry      JSONB         NULL,
    PRIMARY KEY (workflow_id, run_id, node_id),
    FOREIGN KEY (workflow_id, run_id)
        REFERENCES workflow_runs (workflow_id, run_id) ON DELETE CASCADE
);

CREATE INDEX idx_workflow_run_nodes_run
    ON workflow_run_nodes (workflow_id, run_id);

CREATE TABLE workflow_artifact_usages (
    id             BIGSERIAL     PRIMARY KEY,
    workflow_id    UUID          NOT NULL,
    run_id         VARCHAR(64)   NOT NULL,
    node_id        VARCHAR(255)  NOT NULL,
    artifact_id    VARCHAR(64)   NOT NULL,
    owner_id       VARCHAR(255)  NULL,
    function_name  VARCHAR(255)  NULL,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    FOREIGN KEY (workflow_id, run_id)
        REFERENCES workflow_runs (workflow_id, run_id) ON DELETE CASCADE,
    FOREIGN KEY (artifact_id)
        REFERENCES code_artifacts (artifact_id) ON DELETE CASCADE
);

CREATE INDEX idx_workflow_artifact_usages_owner
    ON workflow_artifact_usages (owner_id, created_at DESC);

CREATE INDEX idx_workflow_artifact_usages_workflow_run
    ON workflow_artifact_usages (workflow_id, run_id, created_at DESC);

CREATE INDEX idx_workflow_artifact_usages_artifact
    ON workflow_artifact_usages (artifact_id, created_at DESC);

CREATE TABLE workflow_rag_collection_usages (
    id               BIGSERIAL     PRIMARY KEY,
    workflow_id      UUID          NOT NULL,
    run_id           VARCHAR(64)   NOT NULL,
    node_id          VARCHAR(255)  NOT NULL,
    owner_id         VARCHAR(255)  NULL,
    collection       VARCHAR(255)  NOT NULL,
    chunks_ingested  INTEGER       NOT NULL DEFAULT 0,
    metadata_json    JSONB         NULL,
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    FOREIGN KEY (workflow_id, run_id)
        REFERENCES workflow_runs (workflow_id, run_id) ON DELETE CASCADE,
    UNIQUE (workflow_id, run_id, node_id, collection)
);

CREATE INDEX idx_workflow_rag_collection_usages_owner
    ON workflow_rag_collection_usages (owner_id, created_at DESC);

CREATE INDEX idx_workflow_rag_collection_usages_collection
    ON workflow_rag_collection_usages (collection, created_at DESC);

CREATE INDEX idx_workflow_rag_collection_usages_workflow_run_node
    ON workflow_rag_collection_usages (workflow_id, run_id, node_id, created_at DESC);
