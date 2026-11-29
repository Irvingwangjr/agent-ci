# Proposal: v1 Unified GitHub Issue → AGY Dev → PR → AGY Review → Graded Merge Pipeline

## Why
- Indie Studio repositories span multiple stacks (iOS SwiftUI/Xcode, Go+Swift, Node/Playwright, Python) across both Public and Private GitHub repos.
- Pure cloud GitHub Actions cannot run `agy` (local auth) or compile iOS apps cheaply/fast on Linux runners, while previous local watcher scripts lacked a daemon, structured review publisher, CI-failure self-repair, and multi-stack portability.
- Goal: a single portable, zero-dependency repository (`Irvingwangjr/agent-ci`) that runs today on this Mac and can be migrated to any other Mac or Linux machine via `git clone && ./scripts/install.sh`.

## What Changes
1. **Native AGY Custom Agents (`agents/ci-dev/agent.md`, `agents/ci-reviewer/agent.md`)**: Separate system prompts and permissions for coding vs. read-only reviewing, both powered by `agy` (with configurable cross-model defaults such as `gemini-4-neon-high` for Dev and `claude-opus-5-5-high` for Reviewer).
2. **Portable Local Worker Engine (`agent_ci/`)**:
   - 60-second lightweight GitHub Pull loop (zero LLM tokens when idle; no inbound ports/webhooks needed).
   - Isolated `git worktree` execution per Issue/PR.
   - Local pre-PR checks (`local_checks` from `.agent-ci.json`).
   - Structured `--json-schema` outputs for both Dev and Review phases.
   - GitHub PR creation (`Closes #N`), PR Review + inline blocking comments, and Commit Statuses (`agy/local-qa`, `agy/code-review`, `agy/risk-gate`).
   - Automated fix loop for both `request_changes` review threads and failed GitHub Actions CI logs (capped at `max_rounds`, default 3).
   - Deterministic high-risk file guard (`needs-human`) and graded squash auto-merge (`--match-head-commit`).
3. **Public Reusable GitHub Actions Workflows (`.github/workflows/reusable-*.yml`)**:
   - `reusable-risk-gate.yml`, `reusable-ios-qa.yml`, `reusable-node-xhs.yml`, `reusable-go.yml`.
4. **One-Command Install & Repo Bootstrap (`scripts/install.sh`, `agent-ci bootstrap`)**:
   - macOS LaunchAgent / Linux systemd user timer setup.
   - Per-repo onboarding (`.agent-ci.json`, caller workflow, unified labels, branch protection on public repos, watched-repos registry).

## Non-Goals
- No corporate repository access (`raskel-r3-workspace` strictly excluded).
- No exporting personal Google/AGY credentials to GitHub Actions secrets.
- No custom web dashboard in v1 (GitHub Issues/PRs/Commit Statuses serve as the UI).
- No automatic App Store production release submission (merges stop at `main`).

## Impact & Risks
- **Public repo prompt injection**: Mitigated by strict `allowed_actors` allowlist, `--disable-slash-commands`, fork PR rejection, and deterministic Python risk/merge gates.
- **Self-approval API restriction**: Handled by Commit Status gates (`agy/code-review` + `agy/risk-gate`) and `COMMENT` PR Reviews with inline threads; optional GitHub App support can be added later without schema changes.
- **Private repo GitHub Free limits**: Handled by workflow-side / orchestrator-side deterministic merge gate checking `head_sha`, checks, review status, and risk gate before `gh pr merge`.
