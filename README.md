# agent-ci

Portable, zero-dependency **GitHub Issue → AGY Dev Agent → PR → AGY Read-Only Review → Graded Auto-Merge** CI/CD engine.

Designed so **GitHub** is the single control plane & source of truth, while any **macOS or Linux host** running Antigravity CLI (`agy` / `agy-us`) acts as a pull-based worker with zero exposed inbound ports and zero extra API billing.

## End-to-End Flow

```text
GitHub Issue (`agent:ready` or `agent:auto-merge`, authored by allowlisted owner)
  │
  ▼  Local Worker polls every 60s (pure Python + gh CLI, 0 LLM tokens when idle)
[1] Claim Issue (`agent:in-progress`) → Create isolated git worktree `agent/issue-<N>`
[2] `agy --agent ci-dev` implements + writes tests → runs repo `local_checks` (Xcode/Playwright/Go/Python)
[3] Push branch & open PR (`Closes #N`) → publish `agy/local-qa` Commit Status
[4] Deterministic High-Risk Gate (`agy/risk-gate`) + GitHub Actions Reusable CI
[5] `agy --agent ci-reviewer` (fresh read-only session, optional cross-model) reviews diff:
      • Posts PR Review + validated inline comments for blocking issues only (nits in collapsible summary)
      • Publishes `agy/code-review` Commit Status (`success` / `failure`)
[6] Loop or Merge:
      • `request_changes` or failed required CI → auto-fix up to `max_rounds` (default 3) → else `needs-human`
      • High-risk files touched or `agent:ready` → waits for human merge
      • Low-risk + `agent:auto-merge` + CI green + Review approved → `gh pr merge --squash --match-head-commit`
```

## Quick Install (Portable to Any New Mac or Linux Machine)

Prerequisites: `git`, `python3` (3.9+, zero `pip install` needed), `gh` (`gh auth login`), and `agy` (or `agy-us`).

```bash
git clone https://github.com/Irvingwangjr/agent-ci.git
cd agent-ci
./scripts/install.sh
```

What `install.sh` does:
1. Symlinks `~/.local/bin/agent-ci`.
2. Installs native AGY custom agents (`ci-dev`, `ci-reviewer`) into `~/.gemini/config/agents/`.
3. Installs and starts a 60s background daemon (`LaunchAgent` on macOS, `systemd --user` timer on Linux).
4. Runs `agent-ci doctor` to verify all dependencies.

## Onboard Any Repository

```bash
agent-ci bootstrap \
  --repo Irvingwangjr/LapPulse \
  --local-path /path/to/LapPulse \
  --stack ios \
  --control-ref <release-tag-or-full-commit-sha> \
  --apply-protection
```

Supported `--stack` templates: `ios`, `node-xhs`, `go`, `python`.

This creates `.agent-ci.json`, adds `.github/workflows/agent-ci-risk-gate.yml` (calling `Irvingwangjr/agent-ci`'s Reusable Workflow pinned to `--control-ref`), syncs the 4 standard labels (`agent:ready`, `agent:auto-merge`, `agent:in-progress`, `needs-human`), optionally locks branch protection on Public/Pro repos, and registers the repo in `~/.config/agent-ci/repos.json`.

## Useful Commands

```bash
agent-ci doctor                       # Verify gh, agy, git, custom agents
agent-ci status                       # Inspect watched repos & state
agent-ci run-once --dry-run           # Preview actions without executing
agent-ci run-once --repo owner/repo   # Run one immediate tick for a single repo
agent-ci poll --interval 60           # Run foreground polling loop
./scripts/uninstall.sh                # Stop & remove background daemon
```

## Reusable GitHub Actions Workflows

Any Public or Private repository can call:
- `Irvingwangjr/agent-ci/.github/workflows/reusable-risk-gate.yml@<ref>`
- `Irvingwangjr/agent-ci/.github/workflows/reusable-ios-qa.yml@<ref>`
- `Irvingwangjr/agent-ci/.github/workflows/reusable-node-xhs.yml@<ref>`
- `Irvingwangjr/agent-ci/.github/workflows/reusable-go.yml@<ref>`

**Pinning recommendation**: Always pin `<ref>` (`{{CONTROL_REF}}` in `templates/caller-agent-ci.yml`, passed via `--control-ref` in `agent-ci bootstrap`) to an immutable **full 40-char commit SHA** or a **release tag** (e.g. `v0.1.0`) rather than mutable `@main` so upstream branch updates cannot silently alter workflow execution.

**Enforcing the Risk Gate in Branch Protection**:
- `reusable-risk-gate.yml` reads `high_risk_paths` strictly from the PR's base branch (`origin/<base_ref>:.agent-ci.json`, never from the PR head), inspects all paginated PR files including `previous_filename` on renames, labels `needs-human`, removes `agent:auto-merge`, and **exits non-zero (`1`)** on any match.
- When invoked via `templates/caller-agent-ci.yml`, GitHub Actions publishes the Check Run as **`risk-gate / risk-gate`** (distinct from the local worker's `agy/risk-gate` commit status). Add `risk-gate / risk-gate` as a required status check in your branch protection / ruleset to block unreviewed merges of high-risk PRs (configure an admin/ruleset bypass or `enforce_admins: false` if humans should be able to merge approved high-risk PRs directly).

## Safe Self-Update CD (Opt-In)

Repositories (including `agent-ci` itself) can opt into safe local fast-forward deployment in `.agent-ci.json`:

```json
"cd": {
  "auto_pull_main": true,
  "post_pull_verify": ["python3 -m unittest discover -s tests -v"],
  "post_pull_commands": ["agent-ci install-agents"]
}
```

Guardrails: only pulls when the local repo is cleanly on `default_branch` (`git status --porcelain` empty), verifies the exact `remote_sha` in an isolated detached worktree **before** fast-forwarding strictly to that verified SHA (`git merge --ff-only <remote_sha>`), and never runs `git reset --hard` on your working tree.

## Security Guardrails
- **Allowlist-only execution**: Issues and comments from accounts outside `allowed_actors` are strictly ignored.
- **No fork PR execution**: Fork PRs are never checked out or executed on the worker host.
- **Isolated worktrees**: Primary checkouts are never touched; temporary worktrees live in `/tmp/agent-ci-worktrees` and are always removed.
- **Read-only reviewer verification**: Reviewer runs in a detached `--sandbox` worktree and the worker aborts & escalates if `git status --porcelain` is non-empty.
- **Deterministic risk gate**: Protected paths are matched in Python (`fnmatch`), never left solely to LLM judgment.
