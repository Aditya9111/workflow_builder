# YAML-to-LangChain Workflow Engine

A modular, YAML-driven workflow engine that converts declarative workflow definitions into executable LangChain agent pipelines.

## Quick start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your OpenAI API key, AWS credentials, etc.
```

### 3. Run a workflow (CLI)

```bash
python main.py sample_local.yaml
```

### 4. Or run via the API server

```bash
uvicorn api:app --reload --port 8000
```

Then submit a workflow:

```bash
curl -X POST http://localhost:8000/workflows -F "file=@sample_local.yaml"
```

## API endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/workflows` | Upload YAML file to start a workflow (response includes optional `prompt_warnings`) |
| GET | `/workflows/{id}/status` | Get workflow and node statuses |
| POST | `/workflows/{id}/cancel` | Cancel a running workflow |
| GET | `/workflows/{id}/nodes/{node_id}/output` | Get a node's output text |
| GET | `/workflows/{id}/runs/{run_id}/tokens` | Per-node + run totals for LLM token usage (persisted telemetry) |
| GET | `/workflows/{id}/runs/latest/tokens` | Same as above for the latest run |
| GET | `/metrics` | Prometheus scrape (when `PROMETHEUS_METRICS_ENABLED=true` and `prometheus-client` installed) |
| GET | `/rag/collections` | List persisted RAG collections for the configured vector backend; query `q`, `limit`, `offset`, `sort`, `order` |
| POST | `/code-artifacts` | Upload a Python `.py` file as a reusable code artifact |

Interactive docs at `http://localhost:8000/docs`.

### List RAG collections

Collections are **physical** persisted indexes for the configured backend:

- **FAISS (`VECTOR_STORE_BACKEND=faiss`)**: each subdirectory under `VECTOR_STORE_LOCAL_DIR` (local mode) that contains `index.faiss` and `metadata.json`, or each prefix `VECTOR_STORE_S3_PREFIX/<name>/` in `S3_BUCKET` that has `index.faiss` (S3 listing does not download `metadata.json`, so `doc_count` is `null` there).
- **Amazon S3 Vectors (`VECTOR_STORE_BACKEND=s3vectors`)**: reports the configured S3 Vectors index as a single persisted entry (per-index collections live inside S3 Vectors; logical collections are scoped via metadata filtering).

```bash
curl "http://localhost:8000/rag/collections?q=prod&limit=20&offset=0&sort=name&order=asc"
```

Example response:

```json
{
  "collections": [
    {
      "name": "my-corpus",
      "doc_count": 42,
      "size_bytes": 123456,
      "last_modified": "2024-01-15T10:00:00+00:00",
      "location": "local"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0,
  "backend": "faiss",
  "location": "local"
}
```

### Amazon S3 Vectors (native vector backend)

To use Amazon S3 Vectors instead of FAISS files, configure:

- `VECTOR_STORE_BACKEND=s3vectors`
- `AWS_REGION=...`
- `S3VECTORS_BUCKET_NAME=...` (S3 **vector bucket** name)
- `S3VECTORS_INDEX_NAME=...` (vector index name inside that bucket)

Create the resources (example):

```bash
aws s3vectors create-vector-bucket --vector-bucket-name "my-vector-bucket"
aws s3vectors create-index \
  --vector-bucket-name "my-vector-bucket" \
  --index-name "rag-main" \
  --data-type "float32" \
  --dimension 1536 \
  --distance-metric "cosine" \
  --metadata-configuration '{"nonFilterableMetadataKeys":["text"]}'
```

Note: index parameters (dimension / distance metric / non-filterable metadata keys) can’t be changed after creation; to change them you must create a new index.

### Auto-generate ingestion config files (reuse existing nodes)

The repo includes a reuse-first pipeline sample at `sample_yaml/sample_autogen_ingestion_configs.yaml` that does not add new node types/modules:

- `inputNode` reads source data.
- `customCodeNode` (`test_data/custom_code_profile_builder.py`) builds and prepends `[INPUT_PROFILE_JSON]` metadata envelope from upstream CSV text (no `inputNode` code changes required).
- Four specialized `agentNode`s generate:
  - `schema_info`
  - `expected_fields`
  - `dq_checks`
  - `dq_rules`
- A validator `agentNode` checks cross-artifact consistency and emits a manifest JSON.
- Existing `outputFileNode`s persist each artifact + `manifest.json`.

RAG reuse path:
- Each generator node uses `agentRagConfig` with a type-specific collection (for example `cfg_schema`, `cfg_expected`, `cfg_dq_checks`, `cfg_dq_rules`).
- Retrieved examples are injected by the existing agent RAG flow to keep column/pattern style aligned with prior approved configs.

Output files from the sample workflow are written under:
- `./workflow_runs/autogen_configs/schema_info.json`
- `./workflow_runs/autogen_configs/expected_fields.json`
- `./workflow_runs/autogen_configs/dq_checks.json`
- `./workflow_runs/autogen_configs/dq_rules.json`
- `./workflow_runs/autogen_configs/manifest.json`

### Observability & guardrails

- **Correlation**: `trace_id` is generated per API submit (also for CLI via `main.py`) and threaded through `DagRunner` and structured logs (`workflow.obs` logger). Set `OBS_LOG_JSON=1` for one JSON object per line with `workflow_id`, `run_id`, `node_id`, `event`, etc.
- **Tokens**: Usage is captured from LLM responses (and callbacks for structured router paths), aggregated per node and per run, stored in node `telemetry` in state (local/S3 JSON or Postgres — apply `migrations/004_workflow_observability.sql` when using Postgres).
- **Guardrails**: Optional `guardrails` on each node and `guardrailsProfile` on workflow meta (see `models/workflow_schema.py`). Pre/post hooks run around `agentNode` execution via `guardrails/engine.py`.
- **Large input / agent context**: Optional `agentContextConfig` on `agentNode` (`contextStrategy`: `direct` \| `truncate` \| `summarize_then_pass` \| `retrieve_topk`, `contextMaxChars`). Applied after input guardrails and before RAG; see `nodes/context_prep.py`. Completed-node telemetry may include `context_sizing` (original/final chars, strategy, truncated/summarized flags). Example: `sample_yaml/sample_large_input_context.yaml`.
- **Compliance: ephemeral `inputNode` output**: Set `PERSIST_INPUT_NODE_OUTPUT_TO_BLOB=false` so completed `inputNode` results are **not** written to local/S3 (or Postgres output files). The DAG still passes full text in-memory to downstream nodes. Node telemetry includes `output_persistence: ephemeral`. `GET /workflows/{id}/nodes/{node_id}/output` returns **404** with an explicit message for those nodes.
- **Optional agent output encryption (BYO)**: Set `AGENT_OUTPUT_ENCRYPT_ENABLED=true` and `AGENT_OUTPUT_ENCRYPT_CALLABLE=module.path:function` with signature `fn(plaintext, *, workflow_id, run_id, node_id) -> str` (positional-only fallback: `fn(plaintext)`). Persisted blobs are prefixed with `ENC:v1:` plus your returned string. Optional `AGENT_OUTPUT_DECRYPT_CALLABLE` with the same keyword args receives the **inner** payload (without the prefix) and must return plaintext; `StateStore.get_node_output` and the HTTP output route use it when configured. See `storage/output_hooks.py`.
- **Postgres input (`inputNode` + `inputData.postgres_query`)**: SQL is parsed with **pglast** before execution. By default only read-only `SELECT` (including `WITH`/`UNION`/`EXPLAIN SELECT`) is allowed; `SELECT INTO`, multi-statement batches, and DML/DDL are rejected. Configure `inputData.postgresQueryPolicy` (`select_only` \| `disabled`) and env `POSTGRES_INPUT_*` (see `.env.example`). Use a **DB role** limited to `SELECT` on required objects as defense in depth; optional `POSTGRES_INPUT_READONLY_SESSION=true` sets a read-only session in psycopg2.
- **OpenTelemetry**: Optional spans when OTel SDK is configured (`observability/tracing.py`).

## Project structure

```
├── sample.yaml                              # Workflow definition (S3 CSV input)
├── sample_local.yaml                        # Workflow definition (local CSV input)
├── sample_input_generic_local.yaml          # Workflow definition (generic local Excel input)
├── sample_input_generic_s3.yaml             # Workflow definition (generic S3 text input)
├── sample_input_postgres.yaml               # Workflow definition (generic Postgres query input)
├── sample_custom_code_artifact_local.yaml   # Workflow definition (customCodeNode, artifact, local mode)
├── sample_custom_code_artifact_remote.yaml  # Workflow definition (customCodeNode, artifact, remote mode)
├── sample_rag_ingest.yaml                   # Workflow definition (RAG ingest: inputNode -> ragIngestNode)
├── sample_rag_query.yaml                    # Workflow definition (RAG query: inputNode -> agentNode with agentRagConfig)
├── sample_autogen_ingestion_configs.yaml    # Workflow definition (input profile -> 4 config generators -> validator -> file outputs)
├── sample_large_input_context.yaml          # agentContextConfig (large-input strategies) + guardrails
├── test_data/test.csv               # Sample CSV for local testing
├── prompts/                 # Example customAgentConfig YAML snippets for agents
├── config.py                # Settings loaded from .env
├── main.py                  # CLI entry point
├── api.py                   # FastAPI server
├── models/
│   └── workflow_schema.py   # Pydantic models mirroring the YAML schema
├── parser/
│   └── yaml_parser.py       # YAML loader + DAG topological sort
├── nodes/
│   ├── base.py              # BaseNodeExecutor ABC
│   ├── csv_input.py         # inputNode — reads input from local/S3/Postgres
│   ├── agent_node.py        # agentNode — LangChain agent (OpenAI)
│   ├── custom_code_node.py  # customCodeNode — runs uploaded Python artifacts (local/remote)
│   └── output_file.py       # outputFileNode — writes output to file/S3
├── sandbox/
│   └── client.py            # Client for remote custom code sandbox service
├── vectorstore/
│   ├── base.py              # VectorStore protocol
│   ├── factory.py           # Factory returning configured VectorStore implementation
│   ├── faiss_store.py       # FAISS-based VectorStore (local/S3 index storage)
│   ├── s3vectors_store.py   # Amazon S3 Vectors backend (native managed vector index)
│   └── atlas_store.py       # Placeholder for future Atlas Search backend
├── runner/
│   └── dag_runner.py        # Async DAG executor with retries
└── storage/
    └── state_store.py       # Intermediate status persistence (local/S3)
```

## How it works

1. **Parse** -- `sample.yaml` is loaded into Pydantic models. Edges build a DAG, topologically sorted to determine execution order.
2. **Execute** -- The `DagRunner` walks the DAG and runs each node in order with automatic retries (3 attempts, exponential backoff):
   - `inputNode` reads input data (CSV / Excel / text) from local disk, S3, or Postgres, depending on its configuration.
   - `ragIngestNode` ingests upstream text into a vector store collection for later retrieval.
   - `customCodeNode` runs Python artifacts: **local mode** can load a file from `customCodeArtifactConfig.localPath` (or `./code_artifacts_local/<artifactId>/code.py`) without AWS; otherwise code is read from S3 when configured, or use **remote** mode with the sandbox service.
   - `agentNode` builds a LangChain prompt from the YAML agent config, can optionally retrieve RAG context via `agentRagConfig`, and calls OpenAI.
   - `outputFileNode` writes the final result to a local file or S3.

## Writing prompts for `agentNode`

`customAgentConfig` drives the **system** prompt; upstream node outputs are the **user** message (plus optional RAG snippets). Better prompts yield more reliable outputs.

### Checklist

- **Audience and job** — Who reads the answer? What decision should it support?
- **Task** — Use `taskDescription` for step-by-step instructions (not a one-liner). Say what to do with the text in the user message.
- **Output contract** — Use `expectedOutput` for concrete shape: bullets vs paragraphs, sections, max length, “no markdown,” or JSON keys if applicable.
- **Grounding** — If the answer must cite sources, say “only use text in the user message” or rely on RAG snippets your node adds.
- **Failure behavior** — e.g. “If data is missing, say ‘insufficient data’ and stop.”
- **CSV / context** — `customContextPrompt` in `csvContextConfig` is appended to the user message when `useCSVContext` is true; avoid duplicating the same instructions in both `taskDescription` and `customContextPrompt`.

### Engine behavior

- **`sectionedSystemPrompt`** (default `true`): builds the system prompt with `##` sections for Role, Goal, Task, and Expected output. Set to `false` for the legacy single-line `Label: value` style.
- **`systemPromptPrefix` / `systemPromptSuffix`**: optional org-wide text (safety, locale, tone) wrapped around the rest of the system prompt.
- **Submit warnings**: `POST /workflows` returns `prompt_warnings` (non-blocking) when an `agentNode` has very short `taskDescription` / `expectedOutput` or empty role and goal. The CLI logs similar lines as warnings.

### Copy-paste templates

See [`prompts/`](c:\dev\projects\new_worklfow\prompts) for example `customAgentConfig` fragments (summarization, extraction, classification, RAG Q&A).

## Custom code artifacts (customCodeNode)

1. **Upload** a `.py` file via the API:

```bash
curl -X POST "http://localhost:8000/code-artifacts" \
  -F "file=@code.py" \
  -F "default_function_name=main"
```

This stores the file under `s3://$S3_BUCKET/$CODE_ARTIFACTS_PREFIX/<artifact_id>/code.py` and returns:

```json
{ "artifact_id": "...", "default_function_name": "main", ... }
```

2. **Reference** the artifact from a workflow using `customCodeNode`.

**Without S3 (local dev):** set `mode: local` and point `localPath` at a `.py` file, or place `code.py` under `CODE_ARTIFACTS_LOCAL_DIR` / `<artifactId>` / `code.py`.

```yaml
- id: customCodeNode-artifact-local
  type: customCodeNode
  data:
    label: Custom Python (artifact, local)
    customCodeArtifactConfig:
      localPath: ./my_transform.py
      artifactId: my-local-artifact
      functionName: main
      mode: local
      timeoutSeconds: 30
      extraArgs:
        example_arg: 123
```

**With S3:** omit `localPath`, set `artifactId` from the upload response, and configure `S3_BUCKET`; local mode will download from S3 if no local file is found.

3. **Run** the workflow as usual (CLI or API). The output of the custom function is passed as text to downstream nodes (e.g. `agentNode`).
4. **Persist** -- After each node completes, its status and output are saved to the state store (local disk or S3).

## Router agents (conditional branches)

Use a normal **`agentNode`** as the router—no separate `routerNode` type. Downstream branches are selected with **conditional edges** (`condition` on the edge from the router to each branch).

### Structured routing (`agentRouterConfig`)

Add `agentRouterConfig` under the router agent’s `data` (or node root):

| Field | Description |
|-------|-------------|
| `enabled` | When `true`, use structured LLM output for routing. |
| `branches` | Allowed branch keys (e.g. `sales`, `support`). Must align with edge `condition` values. |
| `multiSelectToken` | Default `both`. When this token appears in the route, **all** listed branches are activated (each edge whose `condition` is in `branches` matches). |
| `outputMode` | `structured` (default when using routing) or `legacy_text` for the older substring-based behavior. |

The router node’s **stored output** is canonical JSON: `{"branch":"sales"}` or `{"branches":["sales","support"]}`. The DAG runner parses this and matches edge conditions exactly (case-insensitive), avoiding fragile substring matches on free text.

**Legacy:** If `agentRouterConfig` is omitted or `enabled` is false, conditional edges still work using the previous behavior: substring match on the router’s text output, plus a special case when the text contains `both`.

See [`sample_yaml/sample_router_workflow.yaml`](sample_yaml/sample_router_workflow.yaml) for a full example.

## Adding a new node type

1. Create `nodes/my_node.py`
2. Subclass `BaseNodeExecutor` and decorate with `@register_node("myNodeType")`
3. Implement the `execute` method
4. Import the module in `nodes/__init__.py`

No changes needed in the runner, API, or parser code.
