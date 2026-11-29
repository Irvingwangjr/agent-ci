import tempfile
import unittest
from pathlib import Path

from agent_ci.config import DEFAULT_HIGH_RISK_PATHS, match_high_risk_files
from agent_ci.worktree import WorktreeManager, run_git


class TestWorktreeManager(unittest.TestCase):
    def test_get_changed_files_includes_old_path_on_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run_git(["init", "-b", "main"], cwd=repo)
            run_git(["config", "user.email", "test@example.com"], cwd=repo)
            run_git(["config", "user.name", "Test User"], cwd=repo)

            wf = repo / ".github" / "workflows" / "ci.yml"
            wf.parent.mkdir(parents=True, exist_ok=True)
            wf.write_text("name: CI\non: [push]\n", encoding="utf-8")
            run_git(["add", ".github/workflows/ci.yml"], cwd=repo)
            run_git(["commit", "-m", "initial"], cwd=repo)

            run_git(["checkout", "-b", "agent/issue-5"], cwd=repo)
            (repo / "docs").mkdir(exist_ok=True)
            run_git(["mv", ".github/workflows/ci.yml", "docs/ci.yml"], cwd=repo)
            run_git(["commit", "-m", "move workflow"], cwd=repo)

            changed = WorktreeManager.get_changed_files(repo, "main")
            self.assertIn(".github/workflows/ci.yml", changed)
            self.assertIn("docs/ci.yml", changed)
            self.assertEqual(
                match_high_risk_files(changed, DEFAULT_HIGH_RISK_PATHS),
                [".github/workflows/ci.yml"],
            )


if __name__ == "__main__":
    unittest.main()
