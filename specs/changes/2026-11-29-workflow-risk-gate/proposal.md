# Proposal: Harden Reusable Workflow Risk Gate

## Why
`.github/workflows/reusable-risk-gate.yml` and `templates/caller-agent-ci.yml` currently have multiple security and reliability gaps that prevent the workflow from serving as a trustworthy merge gate:
1. **Non-blocking**: On high-risk file matches, the job only applies labels and prints `::warning::`, exiting `0` (success).
2. **Check-name mismatch / unused in branch protection**: The workflow job produces Check Run `risk-gate / risk-gate` (callee job `risk-gate`), whereas `required_ci_checks` / branch protection previously only referenced `agy/risk-gate` (local orchestrator commit status), leaving the workflow check unreferenced and undocumented.
3. **PR-controlled configuration**: On `pull_request`, `actions/checkout` checks out the PR merge commit, so reading `.agent-ci.json` from the working tree allows a PR to clear or weaken `high_risk_paths`.
4. **Truncated file listing & missing rename old paths**: `gh pr view --json files` is subject to response limits and omits `previous_filename` on renamed files, allowing a PR to rename a protected file to an unprotected path without triggering the gate.
5. **Unpinned reusable workflow reference**: `templates/caller-agent-ci.yml` references `@main` instead of supporting pinning to an immutable tag or full commit SHA.

## What Changes
1. Harden `.github/workflows/reusable-risk-gate.yml`:
   - Fetch the PR base branch directly (`refs/heads/<base_ref>`) and read `config_path` exclusively via `git show refs/remotes/origin/<base_ref>:<config_path>` (never from the PR working tree).
   - Fail closed on missing/invalid `BASE_REF`, invalid `CONFIG_PATH`, git fetch errors, or malformed base-branch JSON config; fall back to safe default patterns (`[".github/workflows/*", ".agent-ci.json"]`) only when the config file does not yet exist on the base branch.
   - Fetch all changed PR files via `gh api repos/$GITHUB_REPOSITORY/pulls/$PR_NUMBER/files?per_page=100 --paginate` (handling multi-page concatenated JSON arrays) and include both `filename` and `previous_filename` in deterministic `fnmatch` evaluation.
   - When any high-risk path matches: label `needs-human`, remove `agent:auto-merge`, emit `::error::`, and exit `1` so the check blocks merge when configured as a required check.
2. Update `templates/caller-agent-ci.yml` and `agent_ci/cli.py`:
   - Replace hardcoded `@main` with `{{CONTROL_REF}}` placeholder and add `--control-ref` to `agent-ci bootstrap` (warning when set to a mutable branch name like `main`).
   - Document in the template and `README.md` how to pin to a release tag or 40-char commit SHA, and how to add the resulting Check Run (`risk-gate / risk-gate`, distinct from the local worker's `agy/risk-gate` commit status) to GitHub Branch Protection.
3. Add automated unit tests covering the actual Python script embedded in `.github/workflows/reusable-risk-gate.yml` as well as caller template rendering and `bootstrap --control-ref`.

## Non-Goals
- Changing the local orchestrator's `agy/risk-gate` commit status name or local worker matching pipeline (tracked separately).
- Introducing third-party Python dependencies or external GitHub Actions beyond `actions/checkout@v4`.
