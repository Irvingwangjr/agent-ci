"""agent-ci: Portable GitHub Issue -> AGY Dev -> PR -> AGY Review -> Graded Merge engine."""

from pathlib import Path

__version__ = "0.1.0"

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = PACKAGE_ROOT / "agents"
SCHEMAS_DIR = PACKAGE_ROOT / "schemas"
TEMPLATES_DIR = PACKAGE_ROOT / "templates"
