"""Configuration loading, state persistence, and deterministic high-risk path matching."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Union

LABEL_READY = "agent:ready"
LABEL_AUTO_MERGE = "agent:auto-merge"
LABEL_IN_PROGRESS = "agent:in-progress"
LABEL_NEEDS_HUMAN = "needs-human"

MANAGED_LABELS = (LABEL_READY, LABEL_AUTO_MERGE)

STANDARD_LABELS = (
    (LABEL_READY, "0A84FF", "Queued for AGY Dev Agent (PR waits for human merge after review)"),
    (LABEL_AUTO_MERGE, "30D158", "Queued for AGY Dev Agent (auto-merge if CI green, review clean & low-risk)"),
    (LABEL_IN_PROGRESS, "E5C07B", "AGY Dev Agent is actively working on this Issue"),
    (LABEL_NEEDS_HUMAN, "FF453A", "High-risk diff, unclear spec, retry cap hit, or manually paused"),
)

STATUS_CODE_REVIEW = "agy/code-review"
STATUS_RISK_GATE = "agy/risk-gate"
STATUS_LOCAL_QA = "agy/local-qa"

REVIEW_ROUND_MARKER = "<!-- agy-review-round -->"

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "agent-ci"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "agent-ci"
DEFAULT_REPOS_FILE = DEFAULT_CONFIG_DIR / "repos.json"
DEFAULT_DISCOVERY_FILE = DEFAULT_CONFIG_DIR / "discovery.json"
DEFAULT_STATE_FILE = DEFAULT_STATE_DIR / "state.json"
DEFAULT_LOCK_FILE = DEFAULT_STATE_DIR / "worker.lock"
DEFAULT_XCODE_LOCK_FILE = DEFAULT_STATE_DIR / "xcode.lock"
DEFAULT_LOG_DIR = DEFAULT_STATE_DIR / "logs"

DEFAULT_DEV_MODELS = [
    "gemini-4-neon-medium",
    "gemini-4-carbon-high",
    "claude-sonnet-5-5-medium",
]
DEFAULT_REVIEW_MODELS = [
    "claude-sonnet-5-5-medium",
    "gemini-4-neon-medium",
    "claude-opus-5-5-high",
]
DEFAULT_DEV_MODEL = DEFAULT_DEV_MODELS[0]
DEFAULT_REVIEW_MODEL = DEFAULT_REVIEW_MODELS[0]


def normalize_model_list(
    value: Any,
    default: Optional[Sequence[str]] = None,
    field_name: str = "model",
) -> List[str]:
    """Normalize a model spec (single string or non-empty list of strings) into an ordered list."""
    if value is None:
        if default is None:
            raise ValueError(f"{field_name} must be a non-empty string or list of model names")
        return list(default)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{field_name} must be a non-empty string")
        return [cleaned]
    if isinstance(value, (list, tuple)):
        result: List[str] = []
        seen: Set[str] = set()
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{field_name} entries must be non-empty strings")
            cleaned = item.strip()
            if cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        if not result:
            raise ValueError(f"{field_name} list must not be empty")
        return result
    raise ValueError(f"{field_name} must be a non-empty string or list of model names")

DEFAULT_HIGH_RISK_PATHS: List[str] = []


@dataclass
class RepoConfig:
    stack: str = "generic"
    default_branch: str = "main"
    allowed_actors: Set[str] = field(default_factory=set)
    trusted_bots: Set[str] = field(default_factory=set)
    local_checks: List[str] = field(default_factory=list)
    required_ci_checks: List[str] = field(default_factory=lambda: [STATUS_CODE_REVIEW])
    high_risk_paths: List[str] = field(default_factory=lambda: list(DEFAULT_HIGH_RISK_PATHS))
    dev_models: List[str] = field(default_factory=lambda: list(DEFAULT_DEV_MODELS))
    review_models: List[str] = field(default_factory=lambda: list(DEFAULT_REVIEW_MODELS))
    max_rounds: int = 3
    dev_timeout_seconds: int = 1800
    review_timeout_seconds: int = 480
    local_check_timeout_seconds: int = 600
    max_timeout_continuations: int = 3
    cd_auto_pull_main: bool = False
    cd_post_pull_verify: List[str] = field(default_factory=list)
    cd_post_pull_commands: List[str] = field(default_factory=list)

    @property
    def dev_model(self) -> str:
        return self.dev_models[0]

    @dev_model.setter
    def dev_model(self, value: Union[str, Sequence[str]]) -> None:
        self.dev_models = normalize_model_list(value, DEFAULT_DEV_MODELS, field_name="models.dev")

    @property
    def review_model(self) -> str:
        return self.review_models[0]

    @review_model.setter
    def review_model(self, value: Union[str, Sequence[str]]) -> None:
        self.review_models = normalize_model_list(value, DEFAULT_REVIEW_MODELS, field_name="models.review")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RepoConfig":
        models = data.get("models") or {}
        timeouts = data.get("timeouts") or {}
        cd = data.get("cd") or {}
        actors = data.get("allowed_actors")
        if isinstance(actors, (list, set, tuple)):
            allowed_set = {a.strip() for a in actors if isinstance(a, str) and a.strip()}
        else:
            allowed_set = set()
        raw_bots = data.get("trusted_bots")
        trusted_bots = (
            {b.strip() for b in raw_bots if isinstance(b, str) and b.strip()}
            if isinstance(raw_bots, (list, set, tuple))
            else set()
        )
        return cls(
            stack=str(data.get("stack", "generic")),
            default_branch=str(data.get("default_branch", "main")),
            allowed_actors=allowed_set,
            trusted_bots=trusted_bots,
            local_checks=list(data.get("local_checks") or []),
            required_ci_checks=list(data.get("required_ci_checks") or [STATUS_CODE_REVIEW]),
            high_risk_paths=list(
                data["high_risk_paths"] if "high_risk_paths" in data else DEFAULT_HIGH_RISK_PATHS
            ),
            dev_models=normalize_model_list(models.get("dev"), DEFAULT_DEV_MODELS, field_name="models.dev"),
            review_models=normalize_model_list(
                models.get("review"), DEFAULT_REVIEW_MODELS, field_name="models.review"
            ),
            max_rounds=int(data.get("max_rounds", 3)),
            dev_timeout_seconds=int(timeouts.get("dev_seconds", 1800)),
            review_timeout_seconds=int(timeouts.get("review_seconds", 480)),
            local_check_timeout_seconds=int(timeouts.get("local_check_seconds", 600)),
            max_timeout_continuations=max(0, int(timeouts.get("max_continuations", 3))),
            cd_auto_pull_main=bool(cd.get("auto_pull_main", False)),
            cd_post_pull_verify=list(cd.get("post_pull_verify") or []),
            cd_post_pull_commands=list(cd.get("post_pull_commands") or []),
        )


@dataclass
class WatchedRepo:
    repo: str
    local_path: Path
    enabled: bool = True
    allowed_actors_override: Optional[Set[str]] = None
    dev_model_override: Optional[Union[str, List[str]]] = None
    review_model_override: Optional[Union[str, List[str]]] = None
    high_risk_paths_override: Optional[List[str]] = None
    discovered: bool = False

    def load_repo_config(self) -> RepoConfig:
        cfg_file = self.local_path / ".agent-ci.json"
        raw = load_json(cfg_file, {}) if cfg_file.exists() else {}
        cfg = RepoConfig.from_dict(raw)
        if self.allowed_actors_override:
            cfg.allowed_actors = set(self.allowed_actors_override)
        if self.dev_model_override is not None:
            cfg.dev_models = normalize_model_list(
                self.dev_model_override, DEFAULT_DEV_MODELS, field_name="models.dev"
            )
        if self.review_model_override is not None:
            cfg.review_models = normalize_model_list(
                self.review_model_override, DEFAULT_REVIEW_MODELS, field_name="models.review"
            )
        if self.high_risk_paths_override is not None:
            cfg.high_risk_paths = list(self.high_risk_paths_override)
        return cfg


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


STRICT_GITHUB_REMOTE_RE = re.compile(
    r"^(?i:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


def parse_github_remote_repo(url: str) -> Optional[str]:
    """Strictly extract GitHub owner/repo from an HTTPS or SSH github.com remote URL."""
    m = STRICT_GITHUB_REMOTE_RE.fullmatch(url.strip())
    if not m:
        return None
    owner, repo = m.group(1), m.group(2)
    if owner in {".", ".."} or repo in {".", "..", ".git"}:
        return None
    return f"{owner}/{repo}"


def _get_git_origin_url(repo_dir: Path, timeout: int = 5) -> Optional[str]:
    """Read local git origin remote URL without making any network calls."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    url = proc.stdout.strip()
    return url or None


def resolve_discovery_file(
    repos_file: Path = DEFAULT_REPOS_FILE,
    discovery_file: Optional[Path] = None,
) -> Path:
    """Resolve the discovery.json path paired with a given repos_file."""
    if discovery_file is not None:
        return discovery_file
    if repos_file == DEFAULT_REPOS_FILE:
        return DEFAULT_DISCOVERY_FILE
    return repos_file.parent / "discovery.json"


def discover_watched_repos(discovery_file: Path = DEFAULT_DISCOVERY_FILE) -> List[WatchedRepo]:
    """Scan configured watch_roots (depth 1) for personal github.com repositories."""
    raw = load_json(discovery_file, None)
    if not isinstance(raw, dict):
        return []

    raw_roots = raw.get("watch_roots")
    raw_owners = raw.get("allowed_owners")
    if not isinstance(raw_roots, list) or not isinstance(raw_owners, list):
        return []

    roots = [r.strip() for r in raw_roots if isinstance(r, str) and r.strip()]
    allowed_owners = {o.strip().lower() for o in raw_owners if isinstance(o, str) and o.strip()}
    if not roots or not allowed_owners:
        return []

    raw_excludes = raw.get("exclude_repos")
    exclude_repos = (
        {e.strip().lower() for e in raw_excludes if isinstance(e, str) and e.strip()}
        if isinstance(raw_excludes, list)
        else set()
    )

    raw_models = raw.get("default_models")
    default_models = raw_models if isinstance(raw_models, dict) else {}
    raw_dev_models = default_models.get("dev")
    raw_review_models = default_models.get("review")

    has_default_hr = "default_high_risk_paths" in raw and isinstance(raw["default_high_risk_paths"], list)
    default_hr = list(raw["default_high_risk_paths"]) if has_default_hr else None

    discovered: List[WatchedRepo] = []
    seen_repos: Set[str] = set()
    seen_paths: Set[Path] = set()

    for root_str in roots:
        root_path = Path(os.path.expanduser(root_str)).resolve()
        if not root_path.exists() or not root_path.is_dir():
            continue
        try:
            children = sorted(root_path.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if child.name.startswith("."):
                continue
            try:
                if not child.is_dir():
                    continue
                if not (child / ".git").exists():
                    continue
                resolved_child = child.resolve()
            except OSError:
                continue

            if resolved_child in seen_paths:
                continue

            remote_url = _get_git_origin_url(resolved_child)
            if not remote_url:
                continue

            repo_slug = parse_github_remote_repo(remote_url)
            if not repo_slug:
                continue

            owner, _repo_name = repo_slug.split("/", 1)
            if owner.lower() not in allowed_owners:
                continue
            if repo_slug.lower() in exclude_repos:
                continue
            if repo_slug.lower() in seen_repos:
                continue

            dev_override = list(raw_dev_models) if isinstance(raw_dev_models, list) else raw_dev_models
            review_override = list(raw_review_models) if isinstance(raw_review_models, list) else raw_review_models
            hr_override = list(default_hr) if default_hr is not None else None

            discovered.append(
                WatchedRepo(
                    repo=repo_slug,
                    local_path=resolved_child,
                    enabled=True,
                    allowed_actors_override={owner},
                    dev_model_override=dev_override,
                    review_model_override=review_override,
                    high_risk_paths_override=hr_override,
                    discovered=True,
                )
            )
            seen_repos.add(repo_slug.lower())
            seen_paths.add(resolved_child)

    return discovered


def load_watched_repos(
    repos_file: Path = DEFAULT_REPOS_FILE,
    discovery_file: Optional[Path] = None,
) -> List[WatchedRepo]:
    raw = load_json(repos_file, [])
    if not isinstance(raw, list):
        raw = []
    entries: List[WatchedRepo] = []
    seen_repos: Set[str] = set()
    seen_paths: Set[Path] = set()
    for item in raw:
        if not isinstance(item, dict) or not item.get("repo") or not item.get("local_path"):
            continue
        models = item.get("models") or {}
        actors = item.get("allowed_actors")
        hr_override = list(item["high_risk_paths"]) if "high_risk_paths" in item else None
        allowed_override = (
            {a.strip() for a in actors if isinstance(a, str) and a.strip()}
            if isinstance(actors, (list, set, tuple))
            else None
        )
        repo_slug = str(item["repo"])
        local_path = Path(os.path.expanduser(str(item["local_path"]))).resolve()
        entries.append(
            WatchedRepo(
                repo=repo_slug,
                local_path=local_path,
                enabled=bool(item.get("enabled", True)),
                allowed_actors_override=allowed_override or None,
                dev_model_override=models.get("dev"),
                review_model_override=models.get("review"),
                high_risk_paths_override=hr_override,
                discovered=False,
            )
        )
        seen_repos.add(repo_slug.lower())
        seen_paths.add(local_path)

    resolved_discovery = resolve_discovery_file(repos_file, discovery_file)
    for discovered in discover_watched_repos(resolved_discovery):
        if discovered.repo.lower() in seen_repos or discovered.local_path in seen_paths:
            continue
        entries.append(discovered)
        seen_repos.add(discovered.repo.lower())
        seen_paths.add(discovered.local_path)

    return entries


def register_watched_repo(
    repo: str,
    local_path: Path,
    allowed_actors: Optional[List[str]] = None,
    repos_file: Path = DEFAULT_REPOS_FILE,
) -> None:
    raw = load_json(repos_file, [])
    resolved = str(local_path.resolve())
    updated = False
    for item in raw:
        if item.get("repo") == repo:
            item["local_path"] = resolved
            item["enabled"] = True
            if allowed_actors:
                item["allowed_actors"] = allowed_actors
            updated = True
            break
    if not updated:
        entry: Dict[str, Any] = {
            "repo": repo,
            "local_path": resolved,
            "enabled": True,
        }
        if allowed_actors:
            entry["allowed_actors"] = allowed_actors
        raw.append(entry)
    save_json(repos_file, raw)


def normalize_rel_path(path: str) -> str:
    norm = path.strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def match_high_risk_files(paths: Iterable[str], patterns: Iterable[str]) -> List[str]:
    """Deterministically check repo-relative paths against high-risk glob patterns."""
    hits: List[str] = []
    pat_list = list(patterns)
    for rel in paths:
        norm = normalize_rel_path(rel)
        base = os.path.basename(norm)
        for pat in pat_list:
            if fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(base, pat):
                hits.append(norm)
                break
    return hits
