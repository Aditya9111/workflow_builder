# Prompt snippets for `agentNode`

Copy the YAML under `customAgentConfig` into your workflow’s `agentNode` → `data` → `customAgentConfig` (merge with your `node id` and edges).

Files:

| File | Use case |
|------|----------|
| `summarize_snippet.yaml` | Condense long text with sectioned output |
| `extract_snippet.yaml` | Structured extraction (fields list) |
| `classify_snippet.yaml` | Labels + confidence + short rationale |
| `rag_qa_snippet.yaml` | Answer from retrieved context only |

Adjust `role`, `goal`, and examples to your domain. Keep `taskDescription` and `expectedOutput` specific: vague prompts get weak model behavior.
