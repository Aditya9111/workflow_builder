-- Track usages of code artifacts within workflow runs.

CREATE TABLE workflow_artifact_usages (
    id            BIGSERIAL     PRIMARY KEY,
    workflow_id   VARCHAR(255)  NOT NULL,
    run_id        VARCHAR(64)   NOT NULL,
    node_id       VARCHAR(255)  NOT NULL,
    artifact_id   VARCHAR(64)   NOT NULL,
    owner_id      VARCHAR(255)  NULL,
    function_name VARCHAR(255)  NULL,
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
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

