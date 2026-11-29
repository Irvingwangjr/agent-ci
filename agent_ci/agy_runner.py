"""Headless AGY CLI runner supporting custom agents, model selection, and JSON schemas."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMAS_DIR


@dataclass
class AgyExecutionResult:
    ok: bool
    status: str
    structured_output: Dict[str, Any] = field(default_factory=dict)
    raw_response: str = ""
    conversation_id: str = ""
    duration_seconds: float = 0.0
    usage: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    stderr: str = ""


def resolve_agy_binary(explicit: Optional[str] = None) -> str:
    """Prefer `agy-us` when installed (routes model traffic cleanly), else fallback to `agy`."""
    candidates = [
        explicit,
        os.environ.get("AGENT_CI_AGY_BIN"),
        shutil.which("agy-us"),
        str(Path.home() / ".local" / "bin" / "agy-us"),
        shutil.which("agy"),
        str(Path.home() / ".local" / "bin" / "agy"),
    ]
    for cand in candidates:
        if cand and Path(cand).exists() and os.access(cand, os.X_OK):
            return cand
    raise RuntimeError(
        "Neither `agy-us` nor `agy` binary found in PATH or ~/.local/bin. "
        "Install Antigravity CLI or set AGENT_CI_AGY_BIN."
    )


def _extract_json_object_from_text(text: str) -> Dict[str, Any]:
    """Extract a JSON object from raw response text, including markdown ```json fences."""
    s = text.strip()
    if not s:
        return {}
    try:
        parsed = json.loads(s)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Prefer the last fenced ```json ... ``` or ``` ... ``` block
    fenced = re.findall(r"```(?:json)?\s*\n(.*?)```", s, flags=re.DOTALL | re.IGNORECASE)
    for block in reversed(fenced):
        try:
            parsed = json.loads(block.strip())
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue

    # Fallback: scan for JSON object substrings using raw_decode, returning the last valid dict
    decoder = json.JSONDecoder()
    last_dict: Dict[str, Any] = {}
    idx = 0
    while idx < len(s):
        brace = s.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end = decoder.raw_decode(s, brace)
            if isinstance(obj, dict):
                last_dict = obj
            idx = end
        except json.JSONDecodeError:
            idx = brace + 1
    return last_dict


def validate_against_schema(payload: Any, schema_path: Path) -> Tuple[bool, str]:
    """Validate extracted dict against top-level required keys, types, and enums from schema."""
    if not isinstance(payload, dict) or not payload:
        return False, "payload is not a non-empty JSON object"
    if not schema_path.exists():
        return True, ""
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except Exception:
        return True, ""

    required = schema.get("required") or []
    missing = [k for k in required if k not in payload]
    if missing:
        return False, f"missing required schema keys: {missing}"

    props = schema.get("properties") or {}
    type_map = {
        "string": str,
        "boolean": bool,
        "integer": int,
        "array": list,
        "object": dict,
    }
    for key, spec in props.items():
        if key not in payload:
            continue
        val = payload[key]
        expected_type = spec.get("type")
        if expected_type in type_map:
            if expected_type == "integer" and isinstance(val, bool):
                return False, f"field '{key}' expected integer, got bool"
            if not isinstance(val, type_map[expected_type]):
                return False, f"field '{key}' expected {expected_type}, got {type(val).__name__}"
        if "enum" in spec and val not in spec["enum"]:
            return False, f"field '{key}' value {val!r} not in enum {spec['enum']}"
    return True, ""


def _extract_json_envelope(stdout: str) -> Dict[str, Any]:
    text = stdout.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Handle any stray leading/trailing lines by finding the last JSON object line
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
        raise


class AgyRunner:
    """Executes headless `agy -p` invocations for Dev and Read-Only Review roles."""

    def __init__(self, agy_bin: Optional[str] = None) -> None:
        self._explicit_bin = agy_bin

    @property
    def binary(self) -> str:
        return resolve_agy_binary(self._explicit_bin)

    def build_command(
        self,
        prompt: str,
        agent_name: str,
        model: str,
        schema_path: Path,
        timeout_seconds: int,
        readonly: bool = False,
    ) -> List[str]:
        cmd = [
            self.binary,
            "-p",
            prompt,
            "--agent",
            agent_name,
            "--model",
            model,
            "--output-format",
            "json",
            "--json-schema",
            str(schema_path),
            "--disable-slash-commands",
            "--print-timeout",
            f"{timeout_seconds}s",
        ]
        if readonly:
            cmd.append("--sandbox")
        else:
            cmd.extend(["--mode", "auto", "--dangerously-skip-permissions"])
        return cmd

    def run(
        self,
        prompt: str,
        cwd: Path,
        agent_name: str,
        model: str,
        schema_path: Path,
        timeout_seconds: int = 900,
        readonly: bool = False,
    ) -> AgyExecutionResult:
        cmd = self.build_command(
            prompt=prompt,
            agent_name=agent_name,
            model=model,
            schema_path=schema_path,
            timeout_seconds=timeout_seconds,
            readonly=readonly,
        )
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                text=True,
                capture_output=True,
                timeout=timeout_seconds + 60,
            )
        except subprocess.TimeoutExpired as exc:
            return AgyExecutionResult(
                ok=False,
                status="TIMEOUT",
                error=f"agy timed out after {timeout_seconds}s",
                stderr=(exc.stderr or "") if isinstance(exc.stderr, str) else "",
            )

        if proc.returncode != 0 and not proc.stdout.strip():
            return AgyExecutionResult(
                ok=False,
                status="ERROR",
                error=f"agy exited with code {proc.returncode}: {proc.stderr.strip()[:500]}",
                stderr=proc.stderr,
            )

        try:
            envelope = _extract_json_envelope(proc.stdout)
        except Exception as exc:
            return AgyExecutionResult(
                ok=False,
                status="PARSE_ERROR",
                raw_response=proc.stdout[:2000],
                error=f"Failed to parse agy JSON output: {exc}",
                stderr=proc.stderr,
            )

        status = str(envelope.get("status") or ("SUCCESS" if proc.returncode == 0 else "ERROR"))
        structured = envelope.get("structured_output")
        raw_resp = str(envelope.get("response") or "")
        if not isinstance(structured, dict) or not structured:
            structured = _extract_json_object_from_text(raw_resp)

        schema_ok, schema_err = validate_against_schema(structured, schema_path)
        ok = status.upper() == "SUCCESS" and schema_ok
        err = str(envelope.get("error") or "")
        if not ok and not err:
            err = f"agy returned status={status} with invalid structured_output ({schema_err})"

        return AgyExecutionResult(
            ok=ok,
            status=status,
            structured_output=structured if isinstance(structured, dict) else {},
            raw_response=raw_resp,
            conversation_id=str(envelope.get("conversation_id") or ""),
            duration_seconds=float(envelope.get("duration_seconds") or 0.0),
            usage=dict(envelope.get("usage") or {}),
            error=err,
            stderr=proc.stderr,
        )

    def run_dev(
        self,
        prompt: str,
        cwd: Path,
        model: str,
        timeout_seconds: int = 1200,
    ) -> AgyExecutionResult:
        return self.run(
            prompt=prompt,
            cwd=cwd,
            agent_name="ci-dev",
            model=model,
            schema_path=SCHEMAS_DIR / "dev_result.schema.json",
            timeout_seconds=timeout_seconds,
            readonly=False,
        )

    def run_review(
        self,
        prompt: str,
        cwd: Path,
        model: str,
        timeout_seconds: int = 480,
    ) -> AgyExecutionResult:
        return self.run(
            prompt=prompt,
            cwd=cwd,
            agent_name="ci-reviewer",
            model=model,
            schema_path=SCHEMAS_DIR / "review_result.schema.json",
            timeout_seconds=timeout_seconds,
            readonly=True,
        )
