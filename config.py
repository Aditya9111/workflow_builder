from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    # LLM: use llm_model_id (e.g. "openai:gpt-4o") to switch provider/model via env.
    # If unset, falls back to "openai:{openai_model}" so OPENAI_MODEL still works.
    llm_model_id: str = ""

    aws_region: str = "us-east-1"
    s3_bucket: str = ""
    s3_workflows_prefix: str = "workflows"
    code_artifacts_prefix: str = "code-artifacts"
    # For customCodeNode mode=local: try {code_artifacts_local_dir}/{artifactId}/code.py before S3.
    code_artifacts_local_dir: str = "./code_artifacts_local"

    # Vector store / RAG configuration
    vector_store_backend: Literal["faiss", "atlas", "s3vectors"] = "faiss"
    # Where to physically store vector index files for FAISS.
    vector_store_location: Literal["local", "s3"] = "local"
    vector_store_local_dir: str = "./vector_index"
    vector_store_s3_prefix: str = "vector-indexes"
    # Amazon S3 Vectors (native managed vector store)
    # These refer to an S3 *vector bucket* and a vector index within it.
    s3vectors_bucket_name: str = ""
    s3vectors_index_name: str = ""
    # Filterable metadata key used to scope queries by collection in shared-index mode.
    s3vectors_collection_metadata_key: str = "collection"
    # Retrieval enrichment defaults (can be overridden per agentRagConfig).
    rag_min_score: float = 0.0
    rag_max_per_source: int = 0
    rag_dedupe_exact: bool = True
    rag_hybrid_lexical: bool = False
    rag_rerank_enabled: bool = False
    rag_mmr_enabled: bool = False
    rag_mmr_lambda: float = 0.7
    rag_rrf_k: int = 60
    rag_max_context_chars: int = 0

    state_backend: Literal["local", "s3", "postgres"] = "local"
    local_state_dir: str = "./workflow_runs"

    # Postgres: when state_backend is "postgres", status lives in DB; output files in local/S3.
    database_url: str = ""
    output_storage: Literal["local", "s3"] = "local"
    # Where to store workflow definition YAMLs for onboard/submit flows.
    workflow_definition_storage: Literal["auto", "local", "s3"] = "auto"

    # Custom code execution / sandbox service configuration.
    custom_code_service_url: str = ""
    custom_code_default_timeout: int = 60
    # Default execution mode for custom code artifacts: "remote" or "local".
    custom_code_mode: Literal["remote", "local"] = "remote"

    # Observability: expose Prometheus /metrics when true and prometheus-client installed.
    prometheus_metrics_enabled: bool = False

    # Postgres inputNode: enforce SELECT-only via pglast before psycopg2.execute (default on).
    postgres_input_enforce_select_only: bool = True
    # If True, allows inputData.postgresQueryPolicy=disabled to skip validation
    # only when postgres_input_enforce_select_only is False.
    postgres_input_allow_unsafe_queries: bool = False
    # Use a read-only session for workflow Postgres input queries (defense in depth).
    postgres_input_readonly_session: bool = True

    # Compliance: when False, completed inputNode output is not written to local/S3
    # blob storage (DAG in-memory results unchanged). GET /nodes/.../output returns 404.
    persist_input_node_output_to_blob: bool = True

    # Optional: encrypt agentNode completed outputs before blob write (BYO callable).
    agent_output_encrypt_enabled: bool = False
    # Dotted path: "package.module:function_name"
    agent_output_encrypt_callable: str = ""
    agent_output_decrypt_callable: str = ""

    # Sample workflow templates (landing page catalog). Mutations require X-Admin-Key header.
    sample_templates_admin_key: str = ""
    sample_templates_max_yaml_bytes: int = 512_000

    @model_validator(mode="after")
    def _validate_backend_combinations(self) -> "Settings":
        if self.state_backend == "postgres" and not self.database_url:
            raise ValueError(
                "STATE_BACKEND=postgres requires DATABASE_URL"
            )
        if self.output_storage == "s3" and not self.s3_bucket:
            raise ValueError(
                "OUTPUT_STORAGE=s3 requires S3_BUCKET"
            )
        if self.workflow_definition_storage == "s3" and not self.s3_bucket:
            raise ValueError(
                "WORKFLOW_DEFINITION_STORAGE=s3 requires S3_BUCKET"
            )
        if self.vector_store_backend == "s3vectors":
            if not self.aws_region:
                raise ValueError("VECTOR_STORE_BACKEND=s3vectors requires AWS_REGION")
            if not self.s3vectors_bucket_name:
                raise ValueError(
                    "VECTOR_STORE_BACKEND=s3vectors requires S3VECTORS_BUCKET_NAME"
                )
            if not self.s3vectors_index_name:
                raise ValueError(
                    "VECTOR_STORE_BACKEND=s3vectors requires S3VECTORS_INDEX_NAME"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
