import tempfile
import unittest
from pathlib import Path

from agent_ci.config import (
    RepoConfig,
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
        self.assertEqual(cfg.review_model, "claude-opus-5-5-high")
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


if __name__ == "__main__":
    unittest.main()
