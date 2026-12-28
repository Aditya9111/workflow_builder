-- Curated sample workflow YAML templates for landing page / UI catalog.
-- Separate from `workflows` (user-onboarded definitions).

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
