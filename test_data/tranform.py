from typing import Any, Dict


def main(payload: Dict[str, Any]) -> str:
    """
    Transform text read by inputNode.

    payload structure (from customCodeNode):
      {
        "workflow_id": ...,
        "node_id": ...,
        "upstream_outputs": { "<input_node_id>": "<file_text>", ... },
        "extra_args": { ... }
      }
    """
    upstream_outputs = payload.get("upstream_outputs", {}) or {}
    # Assume we only have one upstream input node
    raw_text = next(iter(upstream_outputs.values()), "")

    if not raw_text:
        return "No log content received from upstream input node."

    lines = raw_text.splitlines()
    error_lines = [line for line in lines if "ERROR" in line]

    if not error_lines:
        return "No lines contained the word ERROR."

    header = "Filtered error lines from logs:\n"
    return header + "\n".join(error_lines)