"""Headless AGY CLI runner supporting custom agents, model selection, and JSON schemas."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import SCHEMAS_DIR
from .config import normalize_model_list

QUOTA_CAPACITY_ERROR_RE = re.compile(
    r"(?i)(?:"
    r"(?<![a-z0-9])quota(?![a-z0-9])|"
    r"(?<![a-z0-9])rate[\s_-]*limit(?:ed|ing|s)?(?![a-z0-9])|"
    r"(?<![a-z0-9])too\s+many\s+requests(?![a-z0-9])|"
    r"(?<![a-z0-9])resource[\s_-]*exhausted(?![a-z0-9])|"
    r"(?<![a-z0-9])capacity(?![a-z0-9])|"
    r"(?<![a-z0-9])overloaded(?![a-z0-9])|"
    r"(?<![a-z0-9])exhausted(?![a-z0-9])|"
    r"(?<![\w#/])429(?![\w])"
    r")"
)

TIMEOUT_ERROR_RE = re.compile(
    r"(?i)(?:\bprint\s+timeout\s+after\b|\btimed\s+out\b)"
)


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
    model_used: str = ""
    attempted_models: List[str] = field(default_factory=list)
    fallback_from: str = ""

    @property
    def used_fallback(self) -> bool:
        return bool(self.fallback_from and self.fallback_from != self.model_used)


def is_quota_or_capacity_error(result: AgyExecutionResult) -> bool:
    """Return True only when a failed AgyExecutionResult indicates quota, rate-limit, or capacity exhaustion."""
    if result.ok:
        return False
    fields = [result.status, result.error, result.stderr]
    if result.status.upper() != "SUCCESS":
        fields.append(result.raw_response)
    combined = "\n".join(f for f in fields if f)
    return bool(QUOTA_CAPACITY_ERROR_RE.search(combined))


def is_timeout_error(result: AgyExecutionResult) -> bool:
    """Return True when a failed AgyExecutionResult hit a turn/print timeout (excluding quota errors)."""
    if result.ok or is_quota_or_capacity_error(result):
        return False
    if result.status.upper() == "TIMEOUT":
        return True
    combined = "\n".join(f for f in (result.error, result.stderr) if f)
    return bool(TIMEOUT_ERROR_RE.search(combined))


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

    def _run_single(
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
            raw_out = ""
            if isinstance(exc.output, str):
                raw_out = exc.output[:2000]
            elif isinstance(exc.output, bytes):
                raw_out = exc.output.decode("utf-8", errors="replace")[:2000]
            stderr_text = ""
            if isinstance(exc.stderr, str):
                stderr_text = exc.stderr
            elif isinstance(exc.stderr, bytes):
                stderr_text = exc.stderr.decode("utf-8", errors="replace")
            return AgyExecutionResult(
                ok=False,
                status="TIMEOUT",
                raw_response=raw_out,
                error=f"agy timed out after {timeout_seconds}s",
                stderr=stderr_text,
                model_used=model,
            )

        if proc.returncode != 0 and not proc.stdout.strip():
            return AgyExecutionResult(
                ok=False,
                status="ERROR",
                error=f"agy exited with code {proc.returncode}: {proc.stderr.strip()[:500]}",
                stderr=proc.stderr,
                model_used=model,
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
                model_used=model,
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
            model_used=model,
        )

    def run(
        self,
        prompt: str,
        cwd: Path,
        agent_name: str,
        model: Union[str, Sequence[str]],
        schema_path: Path,
        timeout_seconds: int = 900,
        readonly: bool = False,
    ) -> AgyExecutionResult:
        models = normalize_model_list(model, field_name="model")
        attempted: List[str] = []
        last_result: Optional[AgyExecutionResult] = None

        for idx, candidate in enumerate(models):
            attempted.append(candidate)
            result = self._run_single(
                prompt=prompt,
                cwd=cwd,
                agent_name=agent_name,
                model=candidate,
                schema_path=schema_path,
                timeout_seconds=timeout_seconds,
                readonly=readonly,
            )
            result.model_used = candidate
            result.attempted_models = list(attempted)
            if idx > 0:
                result.fallback_from = models[0]
            last_result = result

            if result.ok:
                return result

            if not is_quota_or_capacity_error(result):
                return result

            if idx == len(models) - 1:
                if len(models) > 1:
                    result.error = (
                        f"All models in fallback chain exhausted ({', '.join(attempted)}). "
                        f"Last error ({candidate}): {result.error}"
                    )
                return result

        # Unreachable because models is guaranteed non-empty
        assert last_result is not None
        return last_result

    def run_dev(
        self,
        prompt: str,
        cwd: Path,
        model: Union[str, Sequence[str]],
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
        model: Union[str, Sequence[str]],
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
