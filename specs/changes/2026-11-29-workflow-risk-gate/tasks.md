# Tasks: Harden Reusable Workflow Risk Gate

- [x] Draft proposal, design, and tasks in `specs/changes/2026-11-29-workflow-risk-gate/`
- [x] Harden `.github/workflows/reusable-risk-gate.yml` (base-branch config via `git show`, paginated `gh api` files + `previous_filename`, fail-closed validation, `::error::` + `exit 1` on match)
- [x] Update `templates/caller-agent-ci.yml` to use `{{CONTROL_REF}}`, include `edited` trigger, and document branch protection check name (`risk-gate / risk-gate`) and ref pinning
- [x] Update `agent_ci/cli.py` to support `--control-ref` and substitute `{{CONTROL_REF}}` in `bootstrap`
- [x] Update `README.md` with ref-pinning guidance and branch protection instructions for `risk-gate / risk-gate`
- [x] Add unit tests in `tests/test_workflow_risk_gate.py` and `tests/test_cli.py`
- [x] Run `python3 -m unittest discover -s tests -v` and verify all tests pass
