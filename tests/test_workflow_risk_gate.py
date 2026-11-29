from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "reusable-risk-gate.yml"
CALLER_TEMPLATE_PATH = REPO_ROOT / "templates" / "caller-agent-ci.yml"


def extract_workflow_python_script() -> str:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    match = re.search(
        r"python3 - <<'PY'\n(?P<body>.*?)\n[ \t]*PY(?:\s*$|\n)",
        text,
        re.DOTALL,
    )
    if not match:
        raise AssertionError("Could not extract inline Python script from reusable-risk-gate.yml")
    return textwrap.dedent(match.group("body"))


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.setdefault("GIT_AUTHOR_NAME", "Test")
    env.setdefault("GIT_AUTHOR_EMAIL", "test@example.com")
    env.setdefault("GIT_COMMITTER_NAME", "Test")
    env.setdefault("GIT_COMMITTER_EMAIL", "test@example.com")
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc


class TestReusableRiskGateWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = extract_workflow_python_script()

    def _setup_repo_and_mock_gh(
        self,
        tmp_path: Path,
        base_config: str | None,
        pr_config: str | None,
        files_stdout: str,
        labels_stdout: str = "[]",
        files_exit_code: int = 0,
        label_write_exit_code: int = 0,
        pr_meta_stdout: str | None = None,
        pr_meta_exit_code: int = 0,
    ):
        bare = tmp_path / "origin.git"
        bare.mkdir()
        _git(bare, "init", "--bare", "--initial-branch=main")

        seed = tmp_path / "seed"
        _git(tmp_path, "clone", bare.as_uri(), str(seed))
        (seed / "README.md").write_text("hello\n", encoding="utf-8")
        if base_config is not None:
            (seed / ".agent-ci.json").write_text(base_config, encoding="utf-8")
        _git(seed, "add", "-A")
        _git(seed, "commit", "-m", "initial base")
        _git(seed, "push", "origin", "main")

        # Simulate actions/checkout of a PR branch where working tree may tamper with .agent-ci.json
        work = tmp_path / "work"
        _git(tmp_path, "clone", "--depth=1", bare.as_uri(), str(work))
        _git(work, "checkout", "-b", "pr-head")
        if pr_config is not None:
            (work / ".agent-ci.json").write_text(pr_config, encoding="utf-8")
            _git(work, "add", ".agent-ci.json")
            _git(work, "commit", "-m", "pr tamper config")
        # Remove remote tracking ref to ensure script fetches base_ref itself
        subprocess.run(
            ["git", "update-ref", "-d", "refs/remotes/origin/main"],
            cwd=work,
            check=False,
            capture_output=True,
        )

        if pr_meta_stdout is None:
            inferred_count = 0
            decoder = json.JSONDecoder()
            idx = 0
            while idx < len(files_stdout):
                while idx < len(files_stdout) and files_stdout[idx].isspace():
                    idx += 1
                if idx >= len(files_stdout):
                    break
                try:
                    page, idx = decoder.raw_decode(files_stdout, idx)
                except ValueError:
                    break
                if isinstance(page, list):
                    inferred_count += len(page)
            pr_meta_stdout = json.dumps({"changed_files": inferred_count})

        # Build mock `gh` executable
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        log_file = tmp_path / "gh_calls.jsonl"
        mock_cfg = tmp_path / "gh_mock.json"
        mock_cfg.write_text(
            json.dumps({
                "pr_meta_stdout": pr_meta_stdout,
                "pr_meta_exit_code": pr_meta_exit_code,
                "files_stdout": files_stdout,
                "labels_stdout": labels_stdout,
                "files_exit_code": files_exit_code,
                "label_write_exit_code": label_write_exit_code,
                "log_file": str(log_file),
            }),
            encoding="utf-8",
        )
        gh_bin = bin_dir / "gh"
        gh_bin.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            f"cfg = json.loads(Path({str(mock_cfg)!r}).read_text(encoding='utf-8'))\n"
            "args = sys.argv[1:]\n"
            "stdin_data = sys.stdin.read() if not sys.stdin.isatty() else ''\n"
            "with open(cfg['log_file'], 'a', encoding='utf-8') as f:\n"
            "    f.write(json.dumps({'args': args, 'stdin': stdin_data}) + '\\n')\n"
            "joined = ' '.join(args)\n"
            "if '/pulls/' in joined and '/files' in joined:\n"
            "    if cfg['files_exit_code'] != 0:\n"
            "        sys.stderr.write('mock gh files error\\n')\n"
            "        sys.exit(cfg['files_exit_code'])\n"
            "    sys.stdout.write(cfg['files_stdout'])\n"
            "    sys.exit(0)\n"
            "if '/pulls/' in joined and '/files' not in joined:\n"
            "    if cfg['pr_meta_exit_code'] != 0:\n"
            "        sys.stderr.write('mock gh pr meta error\\n')\n"
            "        sys.exit(cfg['pr_meta_exit_code'])\n"
            "    sys.stdout.write(cfg['pr_meta_stdout'])\n"
            "    sys.exit(0)\n"
            "if '/labels' in joined and '-X' not in args:\n"
            "    sys.stdout.write(cfg['labels_stdout'])\n"
            "    sys.exit(0)\n"
            "if '/labels' in joined and '-X' in args:\n"
            "    if cfg['label_write_exit_code'] != 0:\n"
            "        sys.stderr.write('mock label write forbidden\\n')\n"
            "        sys.exit(cfg['label_write_exit_code'])\n"
            "    sys.stdout.write('[]')\n"
            "    sys.exit(0)\n"
            "sys.stderr.write(f'unexpected gh call: {args}\\n')\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        gh_bin.chmod(gh_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return work, bin_dir, log_file

    def _run_gate(self, work: Path, bin_dir: Path, env_overrides: dict) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env.update({
            "GH_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "Irvingwangjr/demo",
            "PR_NUMBER": "42",
            "BASE_REF": "main",
            "CONFIG_PATH": ".agent-ci.json",
        })
        env.update(env_overrides)
        return subprocess.run(
            [sys.executable, "-c", self.script],
            cwd=work,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_workflow_structure_and_no_unpinned_caller_template(self):
        wf_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        # Ensure GitHub expressions are passed via env:, not interpolated inside the Python script
        self.assertIn("BASE_REF: ${{ github.base_ref }}", wf_text)
        self.assertIn("GITHUB_REPOSITORY: ${{ github.repository }}", wf_text)
        self.assertIn("PR_NUMBER: ${{ github.event.pull_request.number }}", wf_text)
        self.assertIn("CONFIG_PATH: ${{ inputs.config_path }}", wf_text)
        self.assertNotIn("${{", self.script)
        compile(self.script, str(WORKFLOW_PATH), "exec")

        tpl_text = CALLER_TEMPLATE_PATH.read_text(encoding="utf-8")
        self.assertIn("{{CONTROL_REPO}}", tpl_text)
        self.assertIn("{{CONTROL_REF}}", tpl_text)
        self.assertNotIn("reusable-risk-gate.yml@main", tpl_text)
        self.assertIn("risk-gate / risk-gate", tpl_text)

    def test_low_risk_pr_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, log_file = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": "README.md", "status": "modified"}]),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Low-risk diff", proc.stdout)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["args"], ["api", "repos/Irvingwangjr/demo/pulls/42"])
            self.assertIn("--paginate", calls[1]["args"])

    def test_high_risk_pr_blocks_with_exit_one_and_updates_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, log_file = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": ".github/workflows/ci.yml", "status": "modified"}]),
                labels_stdout=json.dumps([{"name": "agent:auto-merge"}]),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("::error::", proc.stdout)
            self.assertIn(".github/workflows/ci.yml", proc.stdout)

            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            post_calls = [c for c in calls if "POST" in c["args"]]
            del_calls = [c for c in calls if "DELETE" in c["args"]]
            self.assertEqual(len(post_calls), 1)
            self.assertEqual(json.loads(post_calls[0]["stdin"]), {"labels": ["needs-human"]})
            self.assertEqual(len(del_calls), 1)
            self.assertIn("agent%3Aauto-merge", " ".join(del_calls[0]["args"]))

    def test_pr_cannot_bypass_gate_by_clearing_high_risk_paths_in_pr_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": ["secret/*", ".agent-ci.json"]}),
                pr_config=json.dumps({"high_risk_paths": []}),
                files_stdout=json.dumps([
                    {"filename": ".agent-ci.json", "status": "modified"},
                    {"filename": "secret/token.txt", "status": "added"},
                ]),
            )
            # Confirm PR working tree actually has tampered empty rules
            self.assertEqual(
                json.loads((work / ".agent-ci.json").read_text(encoding="utf-8")),
                {"high_risk_paths": []},
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("secret/token.txt", proc.stdout)
            self.assertIn(".agent-ci.json", proc.stdout)

    def test_renamed_protected_file_matches_previous_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout=json.dumps([
                    {
                        "filename": "docs/harmless.txt",
                        "previous_filename": ".github/workflows/deploy.yml",
                        "status": "renamed",
                    }
                ]),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn(".github/workflows/deploy.yml", proc.stdout)

    def test_paginated_concatenated_json_arrays_catch_high_risk_on_page_two(self):
        page1 = json.dumps([{"filename": f"src/file_{i}.py", "status": "modified"} for i in range(5)])
        page2 = json.dumps([{"filename": ".agent-ci.json", "status": "modified"}])
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".agent-ci.json"]}),
                pr_config=None,
                files_stdout=page1 + page2,
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn(".agent-ci.json", proc.stdout)

    def test_missing_base_config_falls_back_to_secure_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=None,
                pr_config=json.dumps({"high_risk_paths": []}),
                files_stdout=json.dumps([{"filename": ".agent-ci.json", "status": "added"}]),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("using default high-risk patterns", proc.stdout)

    def test_malformed_base_config_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config="{not valid json",
                pr_config=None,
                files_stdout=json.dumps([{"filename": "README.md"}]),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("failed closed", proc.stderr)

    def test_invalid_config_path_and_missing_base_ref_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": []}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": "README.md"}]),
            )
            p_trav = self._run_gate(work, bin_dir, {"CONFIG_PATH": "../outside.json"})
            self.assertEqual(p_trav.returncode, 1)
            self.assertIn("Invalid config_path", p_trav.stderr)

            p_ref = self._run_gate(work, bin_dir, {"BASE_REF": ""})
            self.assertEqual(p_ref.returncode, 1)
            self.assertIn("BASE_REF", p_ref.stderr)

    def test_label_write_failure_still_exits_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": ".github/workflows/ci.yml"}]),
                labels_stdout=json.dumps([{"name": "agent:auto-merge"}]),
                label_write_exit_code=1,
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("::error::", proc.stdout)

    def test_gh_api_failure_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout="",
                files_exit_code=1,
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("failed closed", proc.stderr)

    def test_pr_reaching_3000_changed_files_fails_closed_and_updates_labels(self):
        for reported_count in (3000, 3005):
            with self.subTest(changed_files=reported_count):
                with tempfile.TemporaryDirectory() as tmp:
                    work, bin_dir, log_file = self._setup_repo_and_mock_gh(
                        Path(tmp),
                        base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                        pr_config=None,
                        files_stdout="[]",
                        labels_stdout=json.dumps([{"name": "agent:auto-merge"}]),
                        pr_meta_stdout=json.dumps({"changed_files": reported_count}),
                    )
                    proc = self._run_gate(work, bin_dir, {})
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("::error::", proc.stdout)
                    self.assertIn("3000", proc.stdout)

                    calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
                    # Should fail before paginating /files
                    self.assertFalse(any("/files" in " ".join(c["args"]) for c in calls))
                    post_calls = [c for c in calls if "POST" in c["args"]]
                    del_calls = [c for c in calls if "DELETE" in c["args"]]
                    self.assertEqual(len(post_calls), 1)
                    self.assertEqual(json.loads(post_calls[0]["stdin"]), {"labels": ["needs-human"]})
                    self.assertEqual(len(del_calls), 1)
                    self.assertIn("agent%3Aauto-merge", " ".join(del_calls[0]["args"]))

    def test_paginated_files_hitting_3000_entries_fails_closed_even_if_meta_stale(self):
        pages = "".join(
            json.dumps([{"filename": f"!/filler_{p:02d}_{i:02d}.txt", "status": "added"} for i in range(100)])
            for p in range(30)
        )
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, log_file = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                pr_config=None,
                files_stdout=pages,
                labels_stdout=json.dumps([{"name": "agent:auto-merge"}]),
                pr_meta_stdout=json.dumps({"changed_files": 2999}),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("::error::", proc.stdout)
            self.assertIn("3000", proc.stdout)

            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            post_calls = [c for c in calls if "POST" in c["args"]]
            del_calls = [c for c in calls if "DELETE" in c["args"]]
            self.assertEqual(len(post_calls), 1)
            self.assertEqual(len(del_calls), 1)

    def test_incomplete_file_listing_below_changed_files_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": f"src/f_{i}.py"} for i in range(5)]),
                pr_meta_stdout=json.dumps({"changed_files": 12}),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Incomplete PR file listing", proc.stderr)

    def test_2999_benign_files_and_renamed_entries_below_limit_pass(self):
        # 1600 renamed benign files produce 3200 paths across 1600 entries (< 3000 API limit)
        renamed_entries = [
            {
                "filename": f"docs/new_{i}.md",
                "previous_filename": f"docs/old_{i}.md",
                "status": "renamed",
            }
            for i in range(1600)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                pr_config=None,
                files_stdout=json.dumps(renamed_entries),
                pr_meta_stdout=json.dumps({"changed_files": 1600}),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Low-risk diff", proc.stdout)

        # Boundary: 2999 benign entries (< 3000) still pass
        entries_2999 = [{"filename": f"src/f_{i}.py", "status": "modified"} for i in range(2999)]
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*", ".agent-ci.json"]}),
                pr_config=None,
                files_stdout=json.dumps(entries_2999),
                pr_meta_stdout=json.dumps({"changed_files": 2999}),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Low-risk diff", proc.stdout)

    def test_pr_metadata_api_failure_or_invalid_changed_files_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": "README.md"}]),
                pr_meta_exit_code=1,
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("failed closed", proc.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=json.dumps({"high_risk_paths": [".github/workflows/*"]}),
                pr_config=None,
                files_stdout=json.dumps([{"filename": "README.md"}]),
                pr_meta_stdout=json.dumps({"changed_files": True}),
            )
            proc = self._run_gate(work, bin_dir, {})
            self.assertEqual(proc.returncode, 1)
            self.assertIn("changed_files", proc.stderr)

    def test_non_pr_event_skips_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, bin_dir, _ = self._setup_repo_and_mock_gh(
                Path(tmp),
                base_config=None,
                pr_config=None,
                files_stdout="[]",
            )
            proc = self._run_gate(work, bin_dir, {"PR_NUMBER": "", "BASE_REF": ""})
            self.assertEqual(proc.returncode, 0)
            self.assertIn("skipping risk gate", proc.stdout)


if __name__ == "__main__":
    unittest.main()
