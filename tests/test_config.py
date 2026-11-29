import json
import tempfile
import unittest
from pathlib import Path

from agent_ci import PACKAGE_ROOT, TEMPLATES_DIR
from agent_ci.config import (
    DEFAULT_DEV_MODELS,
    DEFAULT_HIGH_RISK_PATHS,
    DEFAULT_REVIEW_MODELS,
    RepoConfig,
    WatchedRepo,
    load_json,
    load_watched_repos,
    match_high_risk_files,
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
        expected_dev = ["gemini-4-neon-high", "gemini-4-carbon-high", "claude-sonnet-5-5-high"]
        expected_review = [
            "claude-opus-5-5-high",
            "claude-sonnet-5-5-high",
            "gemini-4-neon-xhigh",
            "gemini-4-neon-high",
        ]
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

    def test_default_high_risk_paths_protect_self_config_and_agent_rules(self):
        hits = match_high_risk_files(
            [
                ".agent-ci.json",
                "agents/ci-dev.md",
                "AGENTS.md",
                "CLAUDE.md",
                "src/app.py",
            ],
            DEFAULT_HIGH_RISK_PATHS,
        )
        self.assertEqual(
            hits,
            [".agent-ci.json", "agents/ci-dev.md", "AGENTS.md", "CLAUDE.md"],
        )

    def test_repo_agent_ci_json_protects_core_gate_files(self):
        repo_cfg_path = Path(__file__).resolve().parent.parent / ".agent-ci.json"
        cfg = RepoConfig.from_dict(load_json(repo_cfg_path, {}))
        protected_samples = [
            ".agent-ci.json",
            "agents/ci-reviewer.md",
            "AGENTS.md",
            "agent_ci/orchestrator.py",
            "agent_ci/config.py",
            "agent_ci/worktree.py",
            "agent_ci/agy_runner.py",
            "scripts/install.sh",
            "scripts/custom.sh",
        ]
        hits = match_high_risk_files(protected_samples + ["README.md"], cfg.high_risk_paths)
        self.assertEqual(hits, protected_samples)


if __name__ == "__main__":
    unittest.main()
