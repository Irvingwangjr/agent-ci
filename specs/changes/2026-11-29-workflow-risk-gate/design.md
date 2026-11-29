# Design: Harden Reusable Workflow Risk Gate

## Threat Model & Security Invariants
1. **Untrusted PR Head**: Anything inside the PR checkout (`.agent-ci.json`, renamed files, PR commits) is attacker/agent-controlled and MUST NOT influence policy rules.
2. **Fail-Closed Policy Loading**: If base branch fetch fails, `BASE_REF` is missing on a PR event, `CONFIG_PATH` attempts path traversal, base config JSON is malformed, the GitHub API fails to return PR metadata/files, or the PR file listing hits/exceeds GitHub's 3000-file `/pulls/{n}/files` truncation limit (or returns fewer entries than `changed_files`), the job MUST exit non-zero (`1`).
3. **Zero Shell Injection**: All GitHub context values (`github.repository`, `github.event.pull_request.number`, `github.base_ref`, `inputs.config_path`) are passed via `env:` and consumed by Python with list-based `subprocess.run(..., shell=False)`.

## Workflow Execution Flow (`.github/workflows/reusable-risk-gate.yml`)
1. Checkout with `actions/checkout@v4` (`fetch-depth: 1`, retaining `origin` credentials).
2. If `PR_NUMBER` is empty (non-PR event), log and exit `0`.
3. Validate `GITHUB_REPOSITORY`, `BASE_REF` (via `git check-ref-format --branch`), and `CONFIG_PATH` (normalized repo-relative path without `..`, `:`, or control chars).
4. Fetch base branch tip from `origin`:
   ```text
   git fetch --no-tags --depth=1 origin -- +refs/heads/<base_ref>:refs/remotes/origin/<base_ref>
   ```
   Verify `refs/remotes/origin/<base_ref>^{commit}` resolves.
5. Check `git cat-file -e refs/remotes/origin/<base_ref>:<config_path>`:
   - Absent on base branch: use secure defaults `[".github/workflows/*", ".agent-ci.json"]`.
   - Present on base branch: read via `git show refs/remotes/origin/<base_ref>:<config_path>`, parse JSON, validate top-level object and `high_risk_paths` list of non-empty strings (or fall back to defaults if `high_risk_paths` key is omitted).
6. Fetch PR metadata (`gh api repos/<repo>/pulls/<pr_number>`) to read `changed_files`, then list all PR files via paginated REST API:
   ```text
   gh api repos/<repo>/pulls/<pr_number>/files?per_page=100 --paginate
   ```
   Decode stdout with `json.JSONDecoder().raw_decode()` in a loop so multi-page concatenated JSON arrays (`[...][...]`) are parsed reliably across all `gh` CLI versions.
   - **Fail-closed truncation guard**: Because GitHub's `/pulls/{n}/files` REST endpoint silently truncates at 3000 files even with `--paginate`, fail closed (label `needs-human`, remove `agent:auto-merge`, emit `::error::`, exit `1`) whenever `changed_files >= 3000` or `len(entries) >= 3000`. Also fail closed (exit `1`) if `len(entries) < changed_files` or PR metadata is missing/invalid.
7. Extract normalized `filename` and `previous_filename` (when present) from every entry, deduplicating while preserving order.
8. Match each path and its basename against normalized `high_risk_paths` patterns using `fnmatch.fnmatchcase`.
9. On match (`len(hits) > 0`):
   - Best-effort label updates via REST API (`POST .../issues/<pr>/labels` for `needs-human`, `DELETE .../issues/<pr>/labels/agent%3Aauto-merge` when present); label errors log a warning and never suppress the gate failure.
   - Emit `::error::` listing matched paths and exit `1`.
10. On zero matches: log summary and exit `0`.

## Caller Workflow & Branch Protection Alignment
- `templates/caller-agent-ci.yml` references:
  ```yaml
  uses: {{CONTROL_REPO}}/.github/workflows/reusable-risk-gate.yml@{{CONTROL_REF}}
  ```
  and includes `edited` in `pull_request.types` so changing a PR's target base branch re-triggers the gate.
- GitHub Actions reports reusable workflow checks as `<caller-job-name> / <callee-job-name>`, so the default caller template produces Check Run `risk-gate / risk-gate` (distinct from the local worker's `agy/risk-gate` Commit Status).
- `agent-ci bootstrap` gains `--control-ref` (default `"main"` with a stderr warning encouraging pinning to an immutable tag or full 40-char commit SHA) and renders both `{{CONTROL_REPO}}` and `{{CONTROL_REF}}`.
- `README.md` documents pinning recommendations (full 40-char SHA or release tag) and adding `risk-gate / risk-gate` to Branch Protection (alongside guidance on admin/ruleset bypass for human-approved high-risk PRs).

## Test Strategy
- Extract the inline Python script directly from `.github/workflows/reusable-risk-gate.yml` in `tests/test_workflow_risk_gate.py` and execute it against temporary git repositories + a mock `gh` executable in `PATH`:
  - PR attempting to clear `high_risk_paths` in `.agent-ci.json` still fails using base branch config.
  - Low-risk PR exits `0`.
  - High-risk PR updates labels (`+needs-human`, `-agent:auto-merge`), emits `::error::`, and exits `1`.
  - Renamed protected file (`previous_filename` matches, new `filename` benign) exits `1`.
  - Multi-page concatenated JSON arrays from `gh api --paginate` catch high-risk files on later pages.
  - Base branch without `.agent-ci.json` falls back to default patterns.
  - Malformed base config, invalid `CONFIG_PATH`, missing `BASE_REF`, or `gh api` failure fail closed (`exit 1`).
  - Non-PR event skips cleanly (`exit 0`).
- Unit tests in `tests/test_cli.py` verify `render_caller_workflow` and `bootstrap --control-ref` rendering and warning/validation behavior.
