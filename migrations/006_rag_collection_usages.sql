-- Track RAG ingestion collection usages within workflow runs.

CREATE TABLE workflow_rag_collection_usages (
    id               BIGSERIAL     PRIMARY KEY,
    workflow_id      VARCHAR(255)  NOT NULL,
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
