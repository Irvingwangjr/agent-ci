import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from agent_ci import __version__
from agent_ci.cli import main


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


if __name__ == "__main__":
    unittest.main()
