# Design: `Depends on: #N` Gating

- Regex matches explicit dependency clauses: `Depends on` or `Blocked by` (optional markdown `*`/`**`, optional `:`) followed by one or more `#<num>` references separated by commas, `and`, `&`, or `+`.
- Self-references (`dep == issue["number"]`) are ignored to avoid accidental deadlock.
- Fast path: if `dep in open_issue_numbers` (already fetched in `run_once`), return unmet (`True`) with zero extra network calls.
- Slow path: if `dep not in open_issue_numbers`, verify `gh.is_issue_closed(repo, dep)` (in case the repo has >30 open issues); fail closed (`False` -> unmet) on API error so blocked issues never prematurely start during transient outages.
- Order: `list_open_issues` returns newest-first; checking eligibility naturally picks only unblocked issues (e.g. `#9` runs while `#10` and `#11` wait silently, then `#10` runs once `#9` closes, then `#11` runs once `#10` closes).
