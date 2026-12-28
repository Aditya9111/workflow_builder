from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class AgentConfig(BaseModel):
    """Configuration for a LangChain agent node, driven entirely by YAML fields."""

    model_config = ConfigDict(extra="allow")

    role: str = ""
    goal: str = ""
    taskDescription: str = ""
    expectedOutput: str = ""
    verbose: bool = True
    # Prepended / appended to the system prompt (org-wide safety, locale, brand voice).
    systemPromptPrefix: str = ""
    systemPromptSuffix: str = ""
    # When True (default), system prompt uses markdown ## sections for each field.
    sectionedSystemPrompt: bool = True


class CsvContextConfig(BaseModel):
    """Controls how CSV data from upstream is injected into an agent's context."""

    model_config = ConfigDict(extra="allow")

    useCSVContext: bool = False
    csvFile: Optional[str] = None
    fileName: str = ""
    contextInfluence: str = "medium"
    contextFormat: str = "summary"
    maxContextRows: int = 100
    customContextPrompt: str = ""


class CsvInputData(BaseModel):
    model_config = ConfigDict(extra="allow")

    inputType: str = "s3"
    s3_path: str = ""
    local_path: str = ""


class GenericInputData(BaseModel):
    """Generic input configuration supporting multiple formats and sources.

    This generalises ``CsvInputData`` so a single node can read from local
    files, S3 objects, or Postgres queries, and handle CSV / Excel / text.
    """

    model_config = ConfigDict(extra="allow")

    # Data format: ``csv`` (default), ``excel``, or ``text``.
    format: str = "csv"

    # Where the input comes from: ``local``, ``s3``, or ``postgres``.
    sourceType: str = "s3"

    # File-based inputs
    s3_path: str = ""
    local_path: str = ""
    sheetName: str = ""

    # Postgres: SQL to run when ``sourceType == "postgres"``.
    postgres_query: str = ""
    # ``select_only`` (default): AST validation allows only read-only SELECT.
    # ``disabled``: skip validation only if env allows (see postgres_input_* settings).
    postgresQueryPolicy: Literal["select_only", "disabled"] = "select_only"


class CustomCodeArtifactConfig(BaseModel):
    """Configuration for running custom Python from an uploaded artifact.

    The artifact itself is a .py file stored in S3 and identified by
    ``artifactId``.  At runtime the engine (or a sandbox service) loads and
    executes ``functionName`` from that file, passing a structured payload.
    """

    model_config = ConfigDict(extra="allow")

    artifactId: str = ""
    functionName: str = ""
    timeoutSeconds: int = 60
    # Execution mode: ``remote`` (sandbox service) or ``local`` for testing.
    mode: str = "remote"
    # When mode is ``local``: path to a ``.py`` file on disk (no S3). Optional if
    # code exists under ``CODE_ARTIFACTS_LOCAL_DIR`` / ``artifactId`` / ``code.py``.
    localPath: str = ""
    extraArgs: dict[str, Any] = {}


class RagIngestConfig(BaseModel):
    """Configuration for ingesting text into a vector store collection."""

    model_config = ConfigDict(extra="allow")

    corpusMode: Literal["upstream_only", "local_zip", "local_dir", "s3_zip", "s3_prefix"] = (
        "upstream_only"
    )
    # Local corpus source (used by local_zip/local_dir).
    corpusPath: str = ""
    # S3 key/prefix under configured bucket (used by s3_zip/s3_prefix).
    corpusS3Path: str = ""
    includeExtensions: list[str] = [".py", ".md", ".yaml", ".yml", ".json", ".txt"]
    excludeGlobs: list[str] = [
        "**/.git/**",
        "**/node_modules/**",
        "**/venv/**",
        "**/__pycache__/**",
    ]
    maxFileBytes: int = 2 * 1024 * 1024
    maxTotalBytes: int = 128 * 1024 * 1024
    maxFiles: int = 5000
    textEncoding: str = "utf-8"
    stripBom: bool = True
    collection: str = "default"
    chunkSize: int = 1000
    chunkOverlap: int = 200
    metadata: dict[str, Any] = {}


class RagRetrieveConfig(BaseModel):
    """Configuration for retrieving relevant chunks from a vector store."""

    model_config = ConfigDict(extra="allow")

    collection: str = "default"
    topK: int = 4
    querySource: str = "upstream"  # "upstream" or "static"
    staticQuery: str = ""


class AgentRagConfig(BaseModel):
    """Optional RAG configuration for agent nodes."""

    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    collection: str = "default"
    topK: int = 4
    # Candidate pool for post-processing (dedupe/diversity/hybrid). If 0, computed from topK.
    fetchK: int = 0
    rrfK: int = 60
    minScore: float = 0.0
    maxPerSource: int = 0
    dedupeExact: bool = True
    hybridLexical: bool = False
    rerankEnabled: bool = False
    mmrEnabled: bool = False
    mmrLambda: float = 0.7
    maxContextChars: int = 0
    requireCitations: bool = True
    abstainThreshold: float = 0.25
    querySource: str = "upstream"  # "upstream" | "static" | "agentField"
    staticQuery: str = ""
    agentField: str = "goal"


class AgentRouterConfig(BaseModel):
    """Optional routing configuration for agent nodes that drive conditional edges.

    When ``enabled`` is True and ``outputMode`` is ``structured``, the agent
    returns a machine-readable route; edge ``condition`` values must match
    branch keys (case-insensitive). Legacy workflows omit this or use
    ``legacy_text`` for substring-based matching.
    """

    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    branches: list[str] = []
    multiSelectToken: str = "both"
    outputMode: Literal["structured", "legacy_text"] = "structured"


class AgentContextConfig(BaseModel):
    """Soft budget and strategy for assembling upstream text before the LLM call.

    This runs **after** guardrails merge upstream into context (see ``DagRunner``)
    and **before** optional RAG retrieval. Use with ``guardrails.input.maxInputBytes``
    for hard caps; use ``contextMaxChars`` for soft shaping of agent-facing text.

    - ``direct``: optional soft cap via ``contextMaxChars`` (truncate with marker).
    - ``truncate``: require a budget; truncate to ``contextMaxChars``.
    - ``summarize_then_pass``: if text exceeds budget (``contextMaxChars`` or default),
      run a summarization LLM call, then pass the summary as context.
    - ``retrieve_topk``: with ``agentRagConfig.enabled``, keep a short excerpt as base
      context and use the full upstream (capped) as the retrieval query; without RAG,
      falls back to ``truncate``.
    """

    model_config = ConfigDict(extra="allow")

    contextMaxChars: int = 0
    contextStrategy: Literal[
        "direct",
        "truncate",
        "summarize_then_pass",
        "retrieve_topk",
    ] = "direct"


class OutputFileConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    filePath: str = ""


class GuardrailRules(BaseModel):
    """Per-side guardrail rules (input before LLM, output after)."""

    model_config = ConfigDict(extra="allow")

    maxInputBytes: Optional[int] = None
    maxOutputChars: Optional[int] = None
    blockPatterns: list[str] = []
    piiRedactPatterns: list[str] = []
    # For blockPatterns matches: block | warn | redact
    patternAction: Literal["block", "warn", "redact"] = "warn"
    onInputTooLarge: Literal["block", "truncate"] = "truncate"
    onOutputTooLarge: Literal["block", "truncate"] = "truncate"


class NodeGuardrailsConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    input: Optional[GuardrailRules] = None
    output: Optional[GuardrailRules] = None


class NodeConfig(BaseModel):
    """
    Generic node in the workflow DAG.

    Uses ``type: str`` (not a Literal) so any new node type added to the YAML
    is accepted without code changes.  ``extra="allow"`` lets unknown fields
    pass through to node executors.

    YAML may place label, configured, draggable, and type-specific config
    (inputData, customAgentConfig, csvContextConfig, outputFileConfig, etc.)
    either at the node root or inside ``data``. A validator copies from ``data``
    to root when missing so executors can always use e.g. node.customAgentConfig.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    type: str
    position: dict[str, Any] = {}
    data: Optional[dict[str, Any]] = None
    configured: bool = False
    draggable: bool = True

    csvInputData: Optional[CsvInputData] = None
    inputData: Optional[GenericInputData] = None
    customCodeArtifactConfig: Optional[CustomCodeArtifactConfig] = None
    ragIngestConfig: Optional[RagIngestConfig] = None
    ragRetrieveConfig: Optional[RagRetrieveConfig] = None
    agentRagConfig: Optional[AgentRagConfig] = None
    agentRouterConfig: Optional[AgentRouterConfig] = None
    agentContextConfig: Optional[AgentContextConfig] = None
    customAgentConfig: Optional[AgentConfig] = None
    csvContextConfig: Optional[CsvContextConfig] = None
    outputFileConfig: Optional[OutputFileConfig] = None
    guardrails: Optional[NodeGuardrailsConfig] = None

    @model_validator(mode="before")
    @classmethod
    def pull_config_from_data(cls, data: Any) -> Any:
        """If config keys are nested under 'data', copy them to root so executors work."""
        if not isinstance(data, dict) or "data" not in data:
            return data
        inner = data.get("data") or {}
        keys_to_pull = (
            "label",
            "configured",
            "draggable",
            "csvInputData",
            "inputData",
            "customCodeArtifactConfig",
            "ragIngestConfig",
            "ragRetrieveConfig",
            "agentRagConfig",
            "agentRouterConfig",
            "agentContextConfig",
            "customAgentConfig",
            "csvContextConfig",
            "outputFileConfig",
            "guardrails",
        )
        for key in keys_to_pull:
            if key in inner and key not in data:
                data[key] = inner[key]
        return data


class EdgeConfig(BaseModel):
    id: str
    source: str
    target: str
    condition: Optional[str] = None


class InputConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    node_id: str = ""
    inputs: dict[str, Any] = {}
    customcode_config: dict[str, Any] = {}
    agent_config: dict[str, Any] = {}
    output_config: list[Any] = []


class ExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    input_config: Optional[InputConfig] = None


class WorkflowMeta(BaseModel):
    model_config = ConfigDict(extra="allow")

    workflow_id: str
    created_at: Optional[str] = None
    execution_config: Optional[ExecutionConfig] = None
    # Reserved for named policy bundles (engine merge hook).
    guardrailsProfile: str = ""
    nodes: list[NodeConfig] = []
    edges: list[EdgeConfig] = []

    @field_validator("created_at", mode="before")
    @classmethod
    def coerce_created_at(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, datetime):
            return v.isoformat()
        return str(v)


class WorkflowConfig(BaseModel):
    """Top-level model representing the full YAML file."""

    workflow: WorkflowMeta
