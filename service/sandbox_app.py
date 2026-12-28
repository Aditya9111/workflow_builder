from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import boto3
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Configuration (via environment)
# ---------------------------------------------------------------------------

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET = os.getenv("S3_BUCKET", "")
CODE_ARTIFACTS_PREFIX = os.getenv("CODE_ARTIFACTS_PREFIX", "code-artifacts")
SANDBOX_MAX_TIMEOUT_SECONDS = int(os.getenv("SANDBOX_MAX_TIMEOUT_SECONDS", "120"))

if not S3_BUCKET:
    raise RuntimeError("S3_BUCKET must be set for sandbox service")

s3_client = boto3.client("s3", region_name=AWS_REGION)


class ExecuteArtifactRequest(BaseModel):
    artifact_id: str
    function_name: str
    payload: Dict[str, Any]
    timeout: int


class ExecuteArtifactResponse(BaseModel):
    ok: bool
    output: Optional[str] = None
    error: Optional[str] = None


@dataclass
class Artifact:
    path: Path


def _artifact_s3_key(artifact_id: str) -> str:
    return f"{CODE_ARTIFACTS_PREFIX}/{artifact_id}/code.py"


def fetch_artifact_to_disk(artifact_id: str) -> Artifact:
    """Download the artifact's code.py from S3 to a local cache file."""
    cache_dir = Path(tempfile.gettempdir()) / "code_artifacts"
    cache_dir.mkdir(parents=True, exist_ok=True)

    local_path = cache_dir / f"{artifact_id}_code.py"
    if not local_path.exists():
        key = _artifact_s3_key(artifact_id)
        s3_client.download_file(S3_BUCKET, key, str(local_path))

    return Artifact(path=local_path)


def run_artifact_function(
    artifact: Artifact,
    function_name: str,
    payload: Dict[str, Any],
    timeout: int,
) -> ExecuteArtifactResponse:
    """Execute function_name from artifact.path in a subprocess with a timeout."""
    effective_timeout = min(timeout, SANDBOX_MAX_TIMEOUT_SECONDS)

    helper_code = textwrap.dedent(
        f"""
        import importlib.util
        import json
        from pathlib import Path

        def main():
            artifact_path = Path({repr(str(artifact.path))})
            fn_name = {function_name!r}
            payload = json.loads({json.dumps(json.dumps(payload))})

            spec = importlib.util.spec_from_file_location("user_module", str(artifact_path))
            if spec is None or spec.loader is None:
                print(json.dumps({{"ok": False, "error": "Cannot load module"}}))
                return

            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            if not hasattr(mod, fn_name):
                print(json.dumps({{"ok": False, "error": f"Function {{fn_name}} not found"}}))
                return

            fn = getattr(mod, fn_name)
            try:
                result = fn(**payload)
            except Exception as exc:  # noqa: BLE001
                print(json.dumps({{"ok": False, "error": str(exc)}}))
                return

            try:
                out = str(result)
            except Exception:
                out = repr(result)

            print(json.dumps({{"ok": True, "output": out}}))

        if __name__ == "__main__":
            main()
        """
    )

    with tempfile.NamedTemporaryFile("w", suffix="_runner.py", delete=False) as tf:
        tf.write(helper_code)
        helper_path = Path(tf.name)

    try:
        proc = subprocess.Popen(
            [sys.executable, str(helper_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            return ExecuteArtifactResponse(
                ok=False,
                error=f"Execution timed out after {effective_timeout} seconds",
            )

        if proc.returncode != 0:
            return ExecuteArtifactResponse(
                ok=False,
                error=f"Non-zero exit code {proc.returncode}. stderr={stderr.strip()}",
            )

        stdout = stdout.strip()
        if not stdout:
            return ExecuteArtifactResponse(
                ok=False,
                error="No output from user code",
            )

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return ExecuteArtifactResponse(
                ok=False,
                error=f"Invalid JSON from user code: {stdout!r}",
            )

        if not data.get("ok"):
            return ExecuteArtifactResponse(
                ok=False,
                error=str(data.get("error", "Unknown error")),
            )

        output = data.get("output", "")
        return ExecuteArtifactResponse(ok=True, output=str(output))
    finally:
        try:
            helper_path.unlink(missing_ok=True)
        except Exception:
            pass


app = FastAPI(title="Custom Code Sandbox Service")


@app.post("/execute-artifact", response_model=ExecuteArtifactResponse)
def execute_artifact(req: ExecuteArtifactRequest) -> ExecuteArtifactResponse:
    if req.timeout <= 0:
        raise HTTPException(status_code=400, detail="timeout must be > 0")

    try:
        artifact = fetch_artifact_to_disk(req.artifact_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch artifact from S3: {exc}",
        )

    return run_artifact_function(
        artifact=artifact,
        function_name=req.function_name,
        payload=req.payload,
        timeout=req.timeout,
    )

