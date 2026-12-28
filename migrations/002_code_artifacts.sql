-- Code artifacts metadata table for tracking custom code uploads.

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

SELECT wau.*, ca.filename
FROM workflow_artifact_usages wau
JOIN code_artifacts ca ON wau.artifact_id = ca.artifact_id
WHERE wau.owner_id = 'owner_123'
ORDER BY wau.created_at DESC;


SELECT wau.workflow_id, wau.run_id, wau.node_id, wau.owner_id
FROM workflow_artifact_usages wau
WHERE wau.artifact_id = 'artifact-abc'
ORDER BY wau.created_at DESC;


SELECT wau.artifact_id, ca.filename, wau.node_id
FROM workflow_artifact_usages wau
JOIN code_artifacts ca ON ca.artifact_id = wau.artifact_id
WHERE wau.workflow_id = 'workflow_x' AND wau.run_id = '20260316-120539-...';