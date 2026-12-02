import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Optional

from agent_ci import PACKAGE_ROOT, TEMPLATES_DIR
from agent_ci.config import (
    DEFAULT_DEV_MODELS,
    DEFAULT_DISCOVERY_FILE,
    DEFAULT_HIGH_RISK_PATHS,
    DEFAULT_REVIEW_MODELS,
    RepoConfig,
    WatchedRepo,
    discover_watched_repos,
    load_json,
    load_watched_repos,
    match_high_risk_files,
    parse_github_remote_repo,
    register_watched_repo,
)


class TestConfig(unittest.TestCase):
    def test_high_risk_matching(self):
        patterns = [
            "*Paywall*.swift",
            ".github/workflows/*",
            "project.yml",
            "fastlane/*",
        ]
        paths = [
            "LapPulse/Views/SettingsView.swift",
            "LapPulse/Views/ProPaywallView.swift",
            ".github/workflows/ios-ci-qa.yml",
            "project.yml",
            "fastlane/metadata.json",
            "README.md",
        ]
        hits = match_high_risk_files(paths, patterns)
        self.assertEqual(
            hits,
            [
                "LapPulse/Views/ProPaywallView.swift",
                ".github/workflows/ios-ci-qa.yml",
                "project.yml",
                "fastlane/metadata.json",
            ],
        )

    def test_repo_config_from_dict(self):
        cfg = RepoConfig.from_dict({
            "stack": "ios",
            "allowed_actors": ["Irvingwangjr"],
            "models": {"dev": "gemini-4-neon-high", "review": "claude-opus-5-5-high"},
            "max_rounds": 2,
            "high_risk_paths": ["secret/*"],
        })
        self.assertEqual(cfg.stack, "ios")
        self.assertEqual(cfg.dev_model, "gemini-4-neon-high")
        self.assertEqual(cfg.dev_models, ["gemini-4-neon-high"])
        self.assertEqual(cfg.review_model, "claude-opus-5-5-high")
        self.assertEqual(cfg.review_models, ["claude-opus-5-5-high"])
        self.assertEqual(cfg.max_rounds, 2)
        self.assertEqual(cfg.high_risk_paths, ["secret/*"])
        self.assertEqual(cfg.trusted_bots, set())

    def test_repo_config_trusted_bots_parsing(self):
        cfg_explicit = RepoConfig.from_dict({
            "trusted_bots": ["review-helper[bot]", "", "  "],
        })
        self.assertEqual(cfg_explicit.trusted_bots, {"review-helper[bot]"})

        cfg_invalid = RepoConfig.from_dict({
            "trusted_bots": "not-a-list",
        })
        self.assertEqual(cfg_invalid.trusted_bots, set())

    def test_repo_config_models_list_and_defaults(self):
        default_cfg = RepoConfig.from_dict({})
        self.assertEqual(default_cfg.dev_models, DEFAULT_DEV_MODELS)
        self.assertEqual(default_cfg.review_models, DEFAULT_REVIEW_MODELS)
        self.assertEqual(default_cfg.dev_model, DEFAULT_DEV_MODELS[0])
        self.assertEqual(default_cfg.review_model, DEFAULT_REVIEW_MODELS[0])

        list_cfg = RepoConfig.from_dict({
            "models": {
                "dev": ["gemini-4-neon-high", "gemini-4-carbon-high", "gemini-4-neon-high"],
                "review": [
                    "claude-opus-5-5-high",
                    "claude-sonnet-5-5-high",
                    "gemini-4-neon-xhigh",
                ],
            }
        })
        self.assertEqual(list_cfg.dev_models, ["gemini-4-neon-high", "gemini-4-carbon-high"])
        self.assertEqual(list_cfg.dev_model, "gemini-4-neon-high")
        self.assertEqual(
            list_cfg.review_models,
            ["claude-opus-5-5-high", "claude-sonnet-5-5-high", "gemini-4-neon-xhigh"],
        )
        self.assertEqual(list_cfg.review_model, "claude-opus-5-5-high")

    def test_repo_config_models_rejects_empty_or_invalid_values(self):
        for bad_value in ("", "   ", [], ["gemini-4-neon-high", ""], [123], 42):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(ValueError):
                    RepoConfig.from_dict({"models": {"dev": bad_value}})

    def test_watched_repo_model_overrides_accept_string_or_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            (repo_dir / ".agent-ci.json").write_text(
                json.dumps({"models": {"dev": "m-base", "review": ["r-base"]}}),
                encoding="utf-8",
            )
            watched_str = WatchedRepo(
                repo="Irvingwangjr/demo",
                local_path=repo_dir,
                dev_model_override="m-override",
                review_model_override=["r-1", "r-2"],
            )
            cfg = watched_str.load_repo_config()
            self.assertEqual(cfg.dev_models, ["m-override"])
            self.assertEqual(cfg.dev_model, "m-override")
            self.assertEqual(cfg.review_models, ["r-1", "r-2"])
            self.assertEqual(cfg.review_model, "r-1")

    def test_repo_and_template_configs_have_expected_fallback_chains(self):
        expected_dev = list(DEFAULT_DEV_MODELS)
        expected_review = list(DEFAULT_REVIEW_MODELS)
        config_files = [PACKAGE_ROOT / ".agent-ci.json"] + sorted(TEMPLATES_DIR.glob(".agent-ci.*.json"))
        self.assertGreaterEqual(len(config_files), 5)
        for cfg_path in config_files:
            with self.subTest(config=str(cfg_path.name)):
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                cfg = RepoConfig.from_dict(raw)
                self.assertEqual(cfg.dev_models, expected_dev)
                self.assertEqual(cfg.review_models, expected_review)

    def test_register_watched_repo_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repos_file = tmp_path / "repos.json"
            repo_dir = tmp_path / "demo"
            repo_dir.mkdir()

            register_watched_repo("Irvingwangjr/demo", repo_dir, ["Irvingwangjr"], repos_file)
            register_watched_repo("Irvingwangjr/demo", repo_dir, ["Irvingwangjr"], repos_file)

            loaded = load_watched_repos(repos_file)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].repo, "Irvingwangjr/demo")
            self.assertEqual(loaded[0].local_path, repo_dir.resolve())

    def test_default_high_risk_paths_is_empty_for_full_autonomy(self):
        self.assertEqual(DEFAULT_HIGH_RISK_PATHS, [])

    def test_repo_config_default_allowed_actors_is_empty(self):
        self.assertEqual(RepoConfig().allowed_actors, set())
        self.assertEqual(RepoConfig.from_dict({}).allowed_actors, set())
        self.assertEqual(RepoConfig.from_dict({"allowed_actors": []}).allowed_actors, set())
        self.assertEqual(RepoConfig.from_dict({"allowed_actors": ["", "  "]}).allowed_actors, set())
        self.assertEqual(RepoConfig.from_dict({"allowed_actors": "alice"}).allowed_actors, set())
        self.assertEqual(
            RepoConfig.from_dict({"allowed_actors": [" alice ", "bob"]}).allowed_actors,
            {"alice", "bob"},
        )

    def test_watched_repo_load_config_empty_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            watched_empty = WatchedRepo("owner/demo", repo_dir)
            self.assertEqual(watched_empty.load_repo_config().allowed_actors, set())

            watched_override = WatchedRepo("owner/demo", repo_dir, allowed_actors_override={"alice"})
            self.assertEqual(watched_override.load_repo_config().allowed_actors, {"alice"})

    def test_explicit_high_risk_paths_protect_self_config_and_agent_rules(self):
        hits = match_high_risk_files(
            [
                ".agent-ci.json",
                "agents/ci-dev.md",
                "AGENTS.md",
                "CLAUDE.md",
                "src/app.py",
            ],
            [".agent-ci.json", "agents/*", "AGENTS.md", "CLAUDE.md"],
        )
        self.assertEqual(
            hits,
            [".agent-ci.json", "agents/ci-dev.md", "AGENTS.md", "CLAUDE.md"],
        )

    def test_repo_agent_ci_json_allows_full_autonomy(self):
        repo_cfg_path = Path(__file__).resolve().parent.parent / ".agent-ci.json"
        cfg = RepoConfig.from_dict(load_json(repo_cfg_path, {}))
        self.assertEqual(cfg.high_risk_paths, [])

    @staticmethod
    def _init_git_repo(repo_dir: Path, remote_url: Optional[str] = None) -> None:
        repo_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", str(repo_dir)], check=True, capture_output=True, text=True)
        if remote_url is not None:
            subprocess.run(
                ["git", "-C", str(repo_dir), "remote", "add", "origin", remote_url],
                check=True,
                capture_output=True,
                text=True,
            )

    def test_strict_parse_github_remote_repo(self):
        self.assertEqual(parse_github_remote_repo("https://github.com/owner1/my-repo.git"), "owner1/my-repo")
        self.assertEqual(parse_github_remote_repo("https://github.com/owner1/my.repo.git"), "owner1/my.repo")
        self.assertEqual(parse_github_remote_repo("https://github.com/owner1/my-repo"), "owner1/my-repo")
        self.assertEqual(parse_github_remote_repo("git@github.com:owner1/my-repo.git"), "owner1/my-repo")
        self.assertEqual(parse_github_remote_repo("ssh://git@github.com/owner1/my-repo.git"), "owner1/my-repo")
        for bad_url in (
            "git@code.byted.org:org/corp-repo.git",
            "https://code.byted.org/github.com/owner1/repo.git",
            "https://gitlab.com/owner1/repo.git",
            "https://github.enterprise.com/owner1/repo.git",
            "https://evil-github.com/owner1/repo.git",
            "http://github.com/owner1/repo.git",
            "https://github.com/owner1/repo/extra",
            "https://github.com/owner1/.git",
        ):
            with self.subTest(bad_url=bad_url):
                self.assertIsNone(parse_github_remote_repo(bad_url))

    def test_discover_missing_or_empty_config_is_noop(self):
        self.assertEqual(DEFAULT_DISCOVERY_FILE.name, "discovery.json")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing = tmp_path / "discovery.json"
            self.assertEqual(discover_watched_repos(missing), [])

            empty_owners = tmp_path / "empty_owners.json"
            empty_owners.write_text(json.dumps({"watch_roots": [str(tmp_path)], "allowed_owners": []}), encoding="utf-8")
            self.assertEqual(discover_watched_repos(empty_owners), [])

            empty_roots = tmp_path / "empty_roots.json"
            empty_roots.write_text(json.dumps({"watch_roots": [], "allowed_owners": ["owner1"]}), encoding="utf-8")
            self.assertEqual(discover_watched_repos(empty_roots), [])

    def test_discover_https_and_ssh_and_rejects_untrusted_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            workspace.mkdir()

            # Valid repos (HTTPS, SCP SSH, ssh://)
            https_repo = workspace / "app-https"
            self._init_git_repo(https_repo, "https://github.com/Owner1/app-https.git")

            ssh_repo = workspace / "app-ssh"
            self._init_git_repo(ssh_repo, "git@github.com:owner1/app-ssh.git")

            ssh_proto_repo = workspace / "app-ssh-proto"
            self._init_git_repo(ssh_proto_repo, "ssh://git@github.com/owner1/app-ssh-proto.git")

            # Must be rejected: corporate remote
            corp_repo = workspace / "corp-repo"
            self._init_git_repo(corp_repo, "git@code.byted.org:org/corp-repo.git")

            # Must be rejected: non-allowed GitHub owner
            stranger_repo = workspace / "stranger-repo"
            self._init_git_repo(stranger_repo, "https://github.com/stranger/repo.git")

            # Must be rejected: non-git directory
            (workspace / "plain-dir").mkdir()

            # Must be rejected: hidden directory with valid git remote
            hidden_repo = workspace / ".hidden-repo"
            self._init_git_repo(hidden_repo, "https://github.com/owner1/hidden-repo.git")

            # Must be rejected: git repo without origin remote
            no_origin_repo = workspace / "no-origin"
            self._init_git_repo(no_origin_repo, None)

            # Must be rejected: depth 2 nested repo
            nested_repo = workspace / "plain-dir" / "nested-repo"
            self._init_git_repo(nested_repo, "https://github.com/owner1/nested-repo.git")

            # Must be skipped via exclude_repos
            excluded_repo = workspace / "archived-repo"
            self._init_git_repo(excluded_repo, "https://github.com/owner1/archived-repo.git")

            discovery_file = tmp_path / "discovery.json"
            discovery_file.write_text(
                json.dumps({
                    "watch_roots": [str(workspace), str(tmp_path / "nonexistent-root")],
                    "allowed_owners": ["owner1"],
                    "default_models": {
                        "dev": ["m-dev-1", "m-dev-2"],
                        "review": ["m-rev-1"],
                    },
                    "default_high_risk_paths": [],
                    "exclude_repos": ["OWNER1/Archived-Repo"],
                }),
                encoding="utf-8",
            )

            discovered = discover_watched_repos(discovery_file)
            by_repo = {entry.repo: entry for entry in discovered}
            self.assertEqual(
                set(by_repo.keys()),
                {"Owner1/app-https", "owner1/app-ssh", "owner1/app-ssh-proto"},
            )

            https_entry = by_repo["Owner1/app-https"]
            self.assertTrue(https_entry.discovered)
            self.assertTrue(https_entry.enabled)
            self.assertEqual(https_entry.local_path, https_repo.resolve())
            self.assertEqual(https_entry.allowed_actors_override, {"Owner1"})
            self.assertEqual(https_entry.dev_model_override, ["m-dev-1", "m-dev-2"])
            self.assertEqual(https_entry.review_model_override, ["m-rev-1"])
            self.assertEqual(https_entry.high_risk_paths_override, [])

            cfg = https_entry.load_repo_config()
            self.assertEqual(cfg.allowed_actors, {"Owner1"})
            self.assertEqual(cfg.dev_models, ["m-dev-1", "m-dev-2"])
            self.assertEqual(cfg.review_models, ["m-rev-1"])
            self.assertEqual(cfg.high_risk_paths, [])

    def test_load_watched_repos_explicit_precedence_and_muting(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            workspace.mkdir()

            muted_dir = workspace / "muted-app"
            self._init_git_repo(muted_dir, "https://github.com/owner1/muted-app.git")

            custom_dir = workspace / "custom-app"
            self._init_git_repo(custom_dir, "https://github.com/owner1/custom-app.git")

            fresh_dir = workspace / "fresh-app"
            self._init_git_repo(fresh_dir, "git@github.com:owner1/fresh-app.git")

            repos_file = tmp_path / "repos.json"
            repos_file.write_text(
                json.dumps([
                    {
                        "repo": "OWNER1/muted-app",
                        "local_path": str(muted_dir),
                        "enabled": False,
                    },
                    {
                        "repo": "owner1/custom-alias",
                        "local_path": str(custom_dir),
                        "enabled": True,
                        "allowed_actors": ["custom-actor"],
                        "models": {"dev": "explicit-dev"},
                    },
                ]),
                encoding="utf-8",
            )

            discovery_file = tmp_path / "discovery.json"
            discovery_file.write_text(
                json.dumps({
                    "watch_roots": [str(workspace)],
                    "allowed_owners": ["owner1"],
                    "default_models": {"dev": ["disc-dev"], "review": ["disc-rev"]},
                    "default_high_risk_paths": [],
                }),
                encoding="utf-8",
            )

            loaded = load_watched_repos(repos_file)
            by_path = {entry.local_path: entry for entry in loaded}
            self.assertEqual(len(loaded), 3)

            # Muted by case-insensitive repo slug in repos.json
            muted = by_path[muted_dir.resolve()]
            self.assertFalse(muted.enabled)
            self.assertFalse(muted.discovered)

            # Overridden by resolved local_path even when slug differs
            custom = by_path[custom_dir.resolve()]
            self.assertEqual(custom.repo, "owner1/custom-alias")
            self.assertEqual(custom.allowed_actors_override, {"custom-actor"})
            self.assertEqual(custom.dev_model_override, "explicit-dev")
            self.assertFalse(custom.discovered)

            # Newly discovered repo merged automatically from sibling discovery.json
            fresh = by_path[fresh_dir.resolve()]
            self.assertEqual(fresh.repo, "owner1/fresh-app")
            self.assertTrue(fresh.enabled)
            self.assertTrue(fresh.discovered)
            self.assertEqual(fresh.allowed_actors_override, {"owner1"})
            self.assertEqual(fresh.dev_model_override, ["disc-dev"])
            self.assertEqual(fresh.review_model_override, ["disc-rev"])

    def test_timeout_continuation_config_defaults_and_clamping(self):
        default_cfg = RepoConfig.from_dict({})
        self.assertEqual(default_cfg.dev_timeout_seconds, 1800)
        self.assertEqual(default_cfg.max_timeout_continuations, 3)

        disabled_cfg = RepoConfig.from_dict({"timeouts": {"dev_seconds": 2400, "max_continuations": 0}})
        self.assertEqual(disabled_cfg.dev_timeout_seconds, 2400)
        self.assertEqual(disabled_cfg.max_timeout_continuations, 0)

        clamped_cfg = RepoConfig.from_dict({"timeouts": {"max_continuations": -5}})
        self.assertEqual(clamped_cfg.max_timeout_continuations, 0)


if __name__ == "__main__":
    unittest.main()
