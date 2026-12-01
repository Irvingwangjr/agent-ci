import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_ci import TEMPLATES_DIR, __version__
from agent_ci.cli import main, parse_github_remote_repo, render_caller_workflow
from agent_ci.config import load_watched_repos, register_watched_repo


class TestCli(unittest.TestCase):
    def test_version_subcommand(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["version"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue()), {"version": __version__})

    def test_agent_ci_script_version(self):
        script = Path(__file__).resolve().parent.parent / "scripts" / "agent-ci"
        proc = subprocess.run(
            [sys.executable, str(script), "version"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(json.loads(proc.stdout), {"version": __version__})

    def test_render_caller_workflow_pins_tag_and_sha(self):
        tpl = (TEMPLATES_DIR / "caller-agent-ci.yml").read_text(encoding="utf-8")
        sha = "a" * 40
        rendered_sha = render_caller_workflow(tpl, "Irvingwangjr/agent-ci", sha)
        self.assertIn(f"uses: Irvingwangjr/agent-ci/.github/workflows/reusable-risk-gate.yml@{sha}", rendered_sha)
        self.assertNotIn("{{CONTROL_REPO}}", rendered_sha)
        self.assertNotIn("{{CONTROL_REF}}", rendered_sha)

        rendered_tag = render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "v0.1.0")
        self.assertIn("uses: Irvingwangjr/agent-ci/.github/workflows/reusable-risk-gate.yml@v0.1.0", rendered_tag)

        with self.assertRaises(ValueError):
            render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "   ")
        with self.assertRaises(ValueError):
            render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "v1\ninjected: true")

    def test_bootstrap_writes_pinned_control_ref_and_warns_on_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "demo"
            repo_dir.mkdir()
            repos_file = tmp_path / "repos.json"

            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient") as mock_gh, \
                 mock.patch("agent_ci.cli.infer_control_repo", return_value="Irvingwangjr/agent-ci"):
                mock_gh.return_value.get_authenticated_user.return_value = "Irvingwangjr"
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    code = main([
                        "bootstrap",
                        "--repo", "Irvingwangjr/demo",
                        "--local-path", str(repo_dir),
                        "--stack", "python",
                        "--control-ref", "v0.2.0",
                        "--repos-file", str(repos_file),
                    ])
            self.assertEqual(code, 0)
            self.assertEqual(err_buf.getvalue(), "")
            payload = json.loads(out_buf.getvalue())
            self.assertEqual(payload["control_ref"], "v0.2.0")
            wf_text = (repo_dir / ".github" / "workflows" / "agent-ci-risk-gate.yml").read_text(encoding="utf-8")
            self.assertIn("reusable-risk-gate.yml@v0.2.0", wf_text)
            mock_gh.return_value.ensure_labels.assert_called_once_with("Irvingwangjr/demo")

            out_buf2 = io.StringIO()
            err_buf2 = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient") as mock_gh2, \
                 mock.patch("agent_ci.cli.infer_control_repo", return_value="Irvingwangjr/agent-ci"):
                mock_gh2.return_value.get_authenticated_user.return_value = "Irvingwangjr"
                with contextlib.redirect_stdout(out_buf2), contextlib.redirect_stderr(err_buf2):
                    code2 = main([
                        "bootstrap",
                        "--repo", "Irvingwangjr/demo",
                        "--local-path", str(repo_dir),
                        "--stack", "python",
                        "--force",
                        "--repos-file", str(repos_file),
                    ])
            self.assertEqual(code2, 0)
            self.assertIn("[WARNING]", err_buf2.getvalue())
            self.assertIn("mutable branch 'main'", err_buf2.getvalue())

    def test_poll_handles_keyboard_interrupt_during_sleep(self):
        out = io.StringIO()
        fake_orch = mock.Mock()
        fake_orch.run_once.return_value = {"events": []}

        @contextlib.contextmanager
        def fake_lock(_path):
            yield True

        with mock.patch("agent_ci.cli.load_watched_repos", return_value=[]), \
             mock.patch("agent_ci.cli.host_lock", side_effect=fake_lock), \
             mock.patch("agent_ci.cli.Orchestrator", return_value=fake_orch), \
             mock.patch("agent_ci.cli.time.sleep", side_effect=KeyboardInterrupt) as mocked_sleep, \
             contextlib.redirect_stdout(out):
            code = main(["poll", "--interval", "15"])

        self.assertEqual(code, 0)
        mocked_sleep.assert_called_once_with(15)
        self.assertIn("[agent-ci] Stopped.", out.getvalue())

    def test_poll_sleeps_after_tick_error_and_stops_on_keyboard_interrupt(self):
        out = io.StringIO()
        err = io.StringIO()

        with mock.patch("agent_ci.cli.load_watched_repos", side_effect=RuntimeError("boom")), \
             mock.patch("agent_ci.cli.time.sleep", side_effect=KeyboardInterrupt) as mocked_sleep, \
             contextlib.redirect_stdout(out), \
             contextlib.redirect_stderr(err):
            code = main(["poll", "--interval", "20"])

        self.assertEqual(code, 0)
        mocked_sleep.assert_called_once_with(20)
        self.assertIn("[agent-ci] Poll error: boom", err.getvalue())
        self.assertIn("[agent-ci] Stopped.", out.getvalue())

    def test_parse_github_remote_repo(self):
        self.assertEqual(parse_github_remote_repo("https://github.com/octocat/agent-ci.git"), "octocat/agent-ci")
        self.assertEqual(parse_github_remote_repo("https://github.com/octocat/agent-ci"), "octocat/agent-ci")
        self.assertEqual(parse_github_remote_repo("https://github.com/octocat/agent-ci/"), "octocat/agent-ci")
        self.assertEqual(parse_github_remote_repo("git@github.com:octocat/agent-ci.git"), "octocat/agent-ci")
        self.assertEqual(parse_github_remote_repo("ssh://git@github.com/octocat/agent-ci.git"), "octocat/agent-ci")
        self.assertIsNone(parse_github_remote_repo("https://gitlab.com/octocat/agent-ci.git"))
        self.assertIsNone(parse_github_remote_repo("not-a-url"))

    def test_doctor_and_status_warn_when_allowed_actors_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repos_file = tmp_path / "repos.json"
            empty_repo = tmp_path / "empty-repo"
            empty_repo.mkdir()
            (empty_repo / ".agent-ci.json").write_text("{}")

            ok_repo = tmp_path / "ok-repo"
            ok_repo.mkdir()
            (ok_repo / ".agent-ci.json").write_text('{"allowed_actors": ["octocat"]}')

            register_watched_repo("octocat/empty-repo", empty_repo, None, repos_file)
            register_watched_repo("octocat/ok-repo", ok_repo, None, repos_file)

            fake_agents = tmp_path / "agents"
            for name in ("ci-dev", "ci-reviewer"):
                d = fake_agents / name
                d.mkdir(parents=True)
                (d / "agent.md").write_text("ok")

            fake_gh = mock.Mock()
            fake_gh.get_authenticated_user.return_value = "octocat"

            doc_out = io.StringIO()
            with mock.patch("agent_ci.cli.GLOBAL_AGENTS_DIR", fake_agents), \
                 mock.patch("agent_ci.cli.resolve_agy_binary", return_value="/usr/local/bin/agy"), \
                 mock.patch("agent_ci.cli.GitHubClient", return_value=fake_gh), \
                 contextlib.redirect_stdout(doc_out):
                code = main(["doctor", "--repos-file", str(repos_file)])

            self.assertEqual(code, 0)
            doc_report = json.loads(doc_out.getvalue())
            self.assertEqual(len(doc_report["warnings"]), 1)
            self.assertIn("octocat/empty-repo", doc_report["warnings"][0])
            self.assertIn("allowed_actors", doc_report["warnings"][0])

            st_out = io.StringIO()
            with contextlib.redirect_stdout(st_out):
                code = main(["status", "--repos-file", str(repos_file)])

            self.assertEqual(code, 0)
            st_report = json.loads(st_out.getvalue())
            self.assertEqual(len(st_report["warnings"]), 1)
            self.assertIn("octocat/empty-repo", st_report["warnings"][0])
            by_repo = {r["repo"]: r for r in st_report["watched_repos"]}
            self.assertEqual(by_repo["octocat/empty-repo"]["allowed_actors"], [])
            self.assertIn("warning", by_repo["octocat/empty-repo"])
            self.assertEqual(by_repo["octocat/ok-repo"]["allowed_actors"], ["octocat"])
            self.assertNotIn("warning", by_repo["octocat/ok-repo"])

    def test_bootstrap_defaults_allowed_actors_from_gh_and_infers_control_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "demo"
            repo_dir.mkdir()
            repos_file = tmp_path / "repos.json"

            fake_gh = mock.Mock()
            fake_gh.get_authenticated_user.return_value = "octocat"

            out = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient", return_value=fake_gh), \
                 mock.patch("agent_ci.cli.infer_control_repo", return_value="octocat/agent-ci"), \
                 contextlib.redirect_stdout(out):
                code = main([
                    "bootstrap",
                    "--repo", "octocat/demo",
                    "--local-path", str(repo_dir),
                    "--stack", "python",
                    "--repos-file", str(repos_file),
                ])

            self.assertEqual(code, 0)
            res = json.loads(out.getvalue())
            self.assertEqual(res["control_repo"], "octocat/agent-ci")
            self.assertEqual(res["allowed_actors"], ["octocat"])
            fake_gh.get_authenticated_user.assert_called_once()
            fake_gh.ensure_labels.assert_called_once_with("octocat/demo")

            cfg_data = json.loads((repo_dir / ".agent-ci.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg_data["allowed_actors"], ["octocat"])

            wf_text = (repo_dir / ".github" / "workflows" / "agent-ci-risk-gate.yml").read_text(encoding="utf-8")
            self.assertIn("octocat/agent-ci/.github/workflows/reusable-risk-gate.yml@main", wf_text)

            watched = load_watched_repos(repos_file)
            self.assertEqual(len(watched), 1)
            self.assertEqual(watched[0].allowed_actors_override, {"octocat"})

    def test_bootstrap_fails_when_control_repo_cannot_be_inferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            err = io.StringIO()
            with mock.patch("agent_ci.cli.infer_control_repo", return_value=None), \
                 contextlib.redirect_stderr(err):
                code = main([
                    "bootstrap",
                    "--repo", "octocat/demo",
                    "--local-path", str(repo_dir),
                    "--stack", "python",
                ])
            self.assertEqual(code, 1)
            self.assertIn("--control-repo", err.getvalue())

    def test_bootstrap_fails_when_gh_user_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            fake_gh = mock.Mock()
            fake_gh.get_authenticated_user.side_effect = RuntimeError("not logged in")
            err = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient", return_value=fake_gh), \
                 mock.patch("agent_ci.cli.infer_control_repo", return_value="octocat/agent-ci"), \
                 contextlib.redirect_stderr(err):
                code = main([
                    "bootstrap",
                    "--repo", "octocat/demo",
                    "--local-path", str(repo_dir),
                    "--stack", "python",
                ])
            self.assertEqual(code, 1)
            self.assertIn("--allowed-actors", err.getvalue())

    def test_doctor_and_status_reflect_discovered_repos(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_dir = tmp_path / "config"
            cfg_dir.mkdir()
            repos_file = cfg_dir / "repos.json"
            discovery_file = cfg_dir / "discovery.json"

            workspace = tmp_path / "workspace"
            workspace.mkdir()

            explicit_repo = workspace / "explicit-app"
            explicit_repo.mkdir()
            register_watched_repo("octocat/explicit-app", explicit_repo, ["octocat"], repos_file)

            discovered_repo = workspace / "auto-app"
            discovered_repo.mkdir()
            subprocess.run(["git", "init", str(discovered_repo)], check=True, capture_output=True, text=True)
            subprocess.run(
                ["git", "-C", str(discovered_repo), "remote", "add", "origin", "https://github.com/octocat/auto-app.git"],
                check=True,
                capture_output=True,
                text=True,
            )

            discovery_file.write_text(
                json.dumps({
                    "watch_roots": [str(workspace)],
                    "allowed_owners": ["octocat"],
                    "default_high_risk_paths": [],
                }),
                encoding="utf-8",
            )

            fake_agents = tmp_path / "agents"
            for name in ("ci-dev", "ci-reviewer"):
                d = fake_agents / name
                d.mkdir(parents=True)
                (d / "agent.md").write_text("ok")

            fake_gh = mock.Mock()
            fake_gh.get_authenticated_user.return_value = "octocat"

            doc_out = io.StringIO()
            with mock.patch("agent_ci.cli.GLOBAL_AGENTS_DIR", fake_agents), \
                 mock.patch("agent_ci.cli.resolve_agy_binary", return_value="/usr/local/bin/agy"), \
                 mock.patch("agent_ci.cli.GitHubClient", return_value=fake_gh), \
                 contextlib.redirect_stdout(doc_out):
                code = main(["doctor", "--repos-file", str(repos_file)])

            self.assertEqual(code, 0)
            doc_report = json.loads(doc_out.getvalue())
            self.assertEqual(doc_report["watched_repos_count"], 2)
            self.assertEqual(doc_report["discovery_file"], str(discovery_file))
            self.assertEqual(doc_report["warnings"], [])

            st_out = io.StringIO()
            with contextlib.redirect_stdout(st_out):
                code = main(["status", "--repos-file", str(repos_file)])

            self.assertEqual(code, 0)
            st_report = json.loads(st_out.getvalue())
            by_repo = {r["repo"]: r for r in st_report["watched_repos"]}
            self.assertEqual(set(by_repo.keys()), {"octocat/explicit-app", "octocat/auto-app"})
            self.assertFalse(by_repo["octocat/explicit-app"]["discovered"])
            self.assertTrue(by_repo["octocat/auto-app"]["discovered"])
            self.assertEqual(by_repo["octocat/auto-app"]["allowed_actors"], ["octocat"])


if __name__ == "__main__":
    unittest.main()
