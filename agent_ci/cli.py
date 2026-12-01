"""CLI entrypoint for agent-ci."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

from . import AGENTS_DIR, PACKAGE_ROOT, TEMPLATES_DIR, __version__
from .agy_runner import resolve_agy_binary
from .config import (
    DEFAULT_LOCK_FILE,
    DEFAULT_REPOS_FILE,
    DEFAULT_STATE_FILE,
    load_json,
    load_watched_repos,
    register_watched_repo,
    save_json,
)
from .github import GitHubClient
from .orchestrator import Orchestrator, host_lock

GLOBAL_AGENTS_DIR = Path.home() / ".gemini" / "config" / "agents"
GITHUB_REMOTE_RE = re.compile(
    r"(?:github\.com[:/])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


def parse_github_remote_repo(url: str) -> Optional[str]:
    """Extract GitHub owner/repo from an HTTPS or SSH remote URL."""
    m = GITHUB_REMOTE_RE.search(url.strip())
    return m.group(1) if m else None


def infer_control_repo(repo_root: Path = PACKAGE_ROOT) -> Optional[str]:
    """Infer owner/repo from the agent-ci checkout's origin git remote."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return parse_github_remote_repo(proc.stdout)


def cmd_version(_args: argparse.Namespace) -> int:
    print(json.dumps({"version": __version__}))
    return 0


def cmd_install_agents(_args: argparse.Namespace) -> int:
    GLOBAL_AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    installed = []
    for agent_dir in sorted(AGENTS_DIR.iterdir()):
        src = agent_dir / "agent.md"
        if not src.exists():
            continue
        dst_dir = GLOBAL_AGENTS_DIR / agent_dir.name
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / "agent.md"
        shutil.copy2(src, dst)
        installed.append(str(dst))
    print(json.dumps({"installed_agents": installed}, indent=2))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    repos_file = Path(getattr(args, "repos_file", DEFAULT_REPOS_FILE))
    report = {
        "version": __version__,
        "gh": shutil.which("gh"),
        "git": shutil.which("git"),
        "agy": None,
        "gh_user": None,
        "installed_agents": [],
        "watched_repos_file": str(repos_file),
        "watched_repos_count": 0,
        "warnings": [],
        "ok": True,
    }
    try:
        report["agy"] = resolve_agy_binary()
    except Exception as exc:
        report["agy_error"] = str(exc)
        report["ok"] = False

    try:
        report["gh_user"] = GitHubClient().get_authenticated_user()
    except Exception as exc:
        report["gh_error"] = str(exc)
        report["ok"] = False

    for name in ("ci-dev", "ci-reviewer"):
        p = GLOBAL_AGENTS_DIR / name / "agent.md"
        if p.exists():
            report["installed_agents"].append(name)
        else:
            report["ok"] = False

    repos = load_watched_repos(repos_file)
    report["watched_repos_count"] = len(repos)
    for r in repos:
        if not r.enabled:
            continue
        cfg = r.load_repo_config()
        if not cfg.allowed_actors:
            report["warnings"].append(
                f"{r.repo}: allowed_actors is empty (fail closed — no issues or PRs will be processed)"
            )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


def cmd_status(args: argparse.Namespace) -> int:
    repos_file = Path(getattr(args, "repos_file", DEFAULT_REPOS_FILE))
    repos = load_watched_repos(repos_file)
    state = load_json(DEFAULT_STATE_FILE, {})
    watched_out = []
    warnings = []
    for r in repos:
        cfg = r.load_repo_config()
        entry_out = {
            "repo": r.repo,
            "local_path": str(r.local_path),
            "enabled": r.enabled,
            "exists": r.local_path.exists(),
            "has_config": (r.local_path / ".agent-ci.json").exists(),
            "allowed_actors": sorted(cfg.allowed_actors),
        }
        if r.enabled and not cfg.allowed_actors:
            warn = f"{r.repo}: allowed_actors is empty (fail closed — no issues or PRs will be processed)"
            entry_out["warning"] = warn
            warnings.append(warn)
        watched_out.append(entry_out)
    out = {
        "watched_repos": watched_out,
        "warnings": warnings,
        "state": state,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    repos = load_watched_repos(Path(args.repos_file))
    with host_lock(DEFAULT_LOCK_FILE) as acquired:
        if not acquired:
            print(json.dumps({"skipped": True, "reason": "Another agent-ci worker holds the host lock"}))
            return 0
        orch = Orchestrator(
            dry_run=args.dry_run,
            chain_review=not args.no_chain_review,
            max_workers=args.workers,
        )
        res = orch.run_once(repos, repo_filter=args.repo)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def cmd_poll(args: argparse.Namespace) -> int:
    interval = max(15, int(args.interval))
    print(f"[agent-ci] Starting foreground poll loop every {interval}s (workers={args.workers})...", flush=True)
    try:
        while True:
            try:
                repos = load_watched_repos(Path(args.repos_file))
                with host_lock(DEFAULT_LOCK_FILE) as acquired:
                    if acquired:
                        orch = Orchestrator(
                            dry_run=args.dry_run,
                            chain_review=not args.no_chain_review,
                            max_workers=args.workers,
                        )
                        res = orch.run_once(repos, repo_filter=args.repo)
                        if res["events"]:
                            print(json.dumps(res, ensure_ascii=False), flush=True)
            except Exception as exc:
                print(f"[agent-ci] Poll error: {exc}", file=sys.stderr, flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[agent-ci] Stopped.", flush=True)
        return 0


def render_caller_workflow(template_text: str, control_repo: str, control_ref: str) -> str:
    repo = control_repo.strip()
    ref = control_ref.strip()
    if not repo or "/" not in repo or any(ch.isspace() for ch in repo):
        raise ValueError(f"Invalid control_repo: {control_repo!r}")
    if not ref or any(ch.isspace() for ch in ref):
        raise ValueError(f"Invalid control_ref: {control_ref!r}")
    return (
        template_text
        .replace("{{CONTROL_REPO}}", repo)
        .replace("{{CONTROL_REF}}", ref)
    )


def cmd_bootstrap(args: argparse.Namespace) -> int:
    local_path = Path(args.local_path).expanduser().resolve()
    if not local_path.exists():
        print(f"[ERROR] local_path does not exist: {local_path}", file=sys.stderr)
        return 1

    stack = args.stack
    tpl_cfg = TEMPLATES_DIR / f".agent-ci.{stack}.json"
    if not tpl_cfg.exists():
        print(f"[ERROR] Unsupported stack '{stack}'. Expected template: {tpl_cfg}", file=sys.stderr)
        return 1

    control_repo = args.control_repo or infer_control_repo()
    if not control_repo:
        print(
            "[ERROR] --control-repo not provided and could not be inferred from agent-ci git origin remote.",
            file=sys.stderr,
        )
        return 1

    caller_tpl = TEMPLATES_DIR / "caller-agent-ci.yml"
    try:
        rendered_caller = render_caller_workflow(
            caller_tpl.read_text(encoding="utf-8"),
            control_repo,
            args.control_ref,
        )
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    gh = GitHubClient()
    allowed_actors = [a.strip() for a in (args.allowed_actors or []) if a and a.strip()]
    if not allowed_actors:
        try:
            login = gh.get_authenticated_user()
        except Exception as exc:
            print(
                f"[ERROR] --allowed-actors not provided and failed to detect gh authenticated user: {exc}",
                file=sys.stderr,
            )
            return 1
        if not login:
            print(
                "[ERROR] --allowed-actors not provided and `gh api user --jq .login` returned empty.",
                file=sys.stderr,
            )
            return 1
        allowed_actors = [login]

    control_ref = args.control_ref.strip()
    if control_ref in {"main", "master"}:
        print(
            f"[WARNING] --control-ref is set to mutable branch '{control_ref}'. "
            "Pin to an immutable release tag (e.g. v0.1.0) or full 40-char commit SHA for production repos.",
            file=sys.stderr,
        )

    dst_cfg = local_path / ".agent-ci.json"
    if not dst_cfg.exists() or args.force:
        tpl_data = load_json(tpl_cfg, {})
        tpl_data["allowed_actors"] = allowed_actors
        save_json(dst_cfg, tpl_data)

    wf_dir = local_path / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    dst_wf = wf_dir / "agent-ci-risk-gate.yml"
    if not dst_wf.exists() or args.force:
        dst_wf.write_text(rendered_caller, encoding="utf-8")

    gh.ensure_labels(args.repo)

    governance = None
    if args.apply_protection:
        cfg_data = load_json(dst_cfg, {})
        req_checks = list(cfg_data.get("required_ci_checks") or ["agy/code-review"])
        governance = gh.configure_public_governance(
            repo=args.repo,
            branch=str(cfg_data.get("default_branch", "main")),
            required_checks=req_checks,
        )

    register_watched_repo(
        repo=args.repo,
        local_path=local_path,
        allowed_actors=allowed_actors,
        repos_file=Path(args.repos_file),
    )

    print(json.dumps({
        "repo": args.repo,
        "local_path": str(local_path),
        "stack": stack,
        "control_repo": control_repo,
        "control_ref": control_ref,
        "allowed_actors": allowed_actors,
        "config_file": str(dst_cfg),
        "workflow_file": str(dst_wf),
        "labels_synced": True,
        "governance": governance,
        "registered_in": str(args.repos_file),
    }, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-ci", description="Portable GitHub Issue -> AGY Dev -> Review CI/CD")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ver = sub.add_parser("version", help="Print agent-ci version as JSON")
    p_ver.set_defaults(func=cmd_version)

    p_doc = sub.add_parser("doctor", help="Check gh, agy, git, custom agents, and watched repos")
    p_doc.add_argument("--repos-file", default=str(DEFAULT_REPOS_FILE))
    p_doc.set_defaults(func=cmd_doctor)

    p_ia = sub.add_parser("install-agents", help="Install ci-dev & ci-reviewer into ~/.gemini/config/agents/")
    p_ia.set_defaults(func=cmd_install_agents)

    p_st = sub.add_parser("status", help="Show watched repos and orchestrator state")
    p_st.add_argument("--repos-file", default=str(DEFAULT_REPOS_FILE))
    p_st.set_defaults(func=cmd_status)

    p_once = sub.add_parser("run-once", help="Run a single poll & execution tick")
    p_once.add_argument("--repo", help="Only process a single owner/repo")
    p_once.add_argument("--repos-file", default=str(DEFAULT_REPOS_FILE))
    p_once.add_argument("--workers", type=int, default=3, help="Max concurrent PR/Issue workers (default: 3)")
    p_once.add_argument("--dry-run", action="store_true", help="Report planned actions without executing")
    p_once.add_argument("--no-chain-review", action="store_true", help="Do not immediately review freshly opened PRs")
    p_once.set_defaults(func=cmd_run_once)

    p_poll = sub.add_parser("poll", help="Run continuous polling loop in foreground")
    p_poll.add_argument("--interval", type=int, default=60, help="Seconds between ticks (default: 60)")
    p_poll.add_argument("--workers", type=int, default=3, help="Max concurrent PR/Issue workers (default: 3)")
    p_poll.add_argument("--repo", help="Only process a single owner/repo")
    p_poll.add_argument("--repos-file", default=str(DEFAULT_REPOS_FILE))
    p_poll.add_argument("--dry-run", action="store_true")
    p_poll.add_argument("--no-chain-review", action="store_true")
    p_poll.set_defaults(func=cmd_poll)

    p_boot = sub.add_parser("bootstrap", help="Onboard a repository to agent-ci")
    p_boot.add_argument("--repo", required=True, help="owner/repo on GitHub")
    p_boot.add_argument("--local-path", required=True, help="Local git checkout path")
    p_boot.add_argument("--stack", required=True, choices=["ios", "node-xhs", "go", "python"])
    p_boot.add_argument(
        "--control-repo",
        default=None,
        help="owner/repo hosting reusable workflows (default: inferred from agent-ci git origin remote)",
    )
    p_boot.add_argument(
        "--control-ref",
        default="main",
        help="Git ref (recommended: release tag or full 40-char commit SHA) for reusable workflow",
    )
    p_boot.add_argument(
        "--allowed-actors",
        nargs="+",
        default=None,
        help="GitHub logins allowed to trigger issues/PRs (default: current gh authenticated user)",
    )
    p_boot.add_argument("--apply-protection", action="store_true", help="Lock main branch protection (Public/Pro repos)")
    p_boot.add_argument("--force", action="store_true", help="Overwrite existing .agent-ci.json and caller workflow")
    p_boot.add_argument("--repos-file", default=str(DEFAULT_REPOS_FILE))
    p_boot.set_defaults(func=cmd_bootstrap)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
