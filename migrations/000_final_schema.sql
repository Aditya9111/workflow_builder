-- Final consolidated PostgreSQL DDL (fresh start, UUID-first workflows).
-- Run this single file on an empty/fresh database.

DROP TABLE IF EXISTS workflow_rag_collection_usages;
DROP TABLE IF EXISTS workflow_artifact_usages;
DROP TABLE IF EXISTS workflow_run_nodes;
DROP TABLE IF EXISTS workflow_runs;
DROP TABLE IF EXISTS workflows;
DROP TABLE IF EXISTS code_artifacts;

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

CREATE TABLE code_artifacts (
    artifact_id        VARCHAR(64)   NOT NULL,
    owner_id           VARCHAR(255)  NULL,
    filename           VARCHAR(255)  NOT NULL,
    s3_code_key        VARCHAR(512)  NOT NULL,
    s3_metadata_key    VARCHAR(512)  NOT NULL,
    default_function   VARCHAR(255)  NULL,
    status             VARCHAR(32)   NOT NULL DEFAULT 'active',
    validated          BOOLEAN       NOT NULL DEFAULT FALSE,
    suspicious_imports TEXT          NULL,
    created_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (artifact_id)
);

CREATE INDEX idx_code_artifacts_owner
    ON code_artifacts (owner_id, created_at DESC);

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

CREATE TABLE workflow_templates (
    template_id    UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    slug           VARCHAR(255)  NULL,
    title          VARCHAR(255)  NOT NULL,
    description    TEXT          NULL,
    category       VARCHAR(128)  NULL,
    tags           JSONB         NULL,
    yaml_body      TEXT          NOT NULL,
    sort_order     INTEGER       NOT NULL DEFAULT 0,
    is_published   BOOLEAN       NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX idx_workflow_templates_slug_unique
    ON workflow_templates (slug)
    WHERE slug IS NOT NULL AND slug <> '';

CREATE INDEX idx_workflow_templates_published_sort
    ON workflow_templates (is_published, sort_order, title);

CREATE INDEX idx_workflow_templates_category
    ON workflow_templates (category)
    WHERE category IS NOT NULL;
