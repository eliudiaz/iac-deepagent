import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.build_skill_zip import build_zip, lint_skill_tree, lint_zip

REPO = Path(__file__).resolve().parents[1]


def test_skill_tree_and_zip_lint(tmp_path: Path) -> None:
    lint_skill_tree(REPO / "skills" / "iac-guardrails")
    output = tmp_path / "iac-guardrails-skill.zip"
    build_zip(output)
    lint_zip(output)
    assert output.is_file()
    assert output.stat().st_size < 50 * 1024 * 1024


def test_standalone_checker_isolated_smoke() -> None:
    script = REPO / "skills" / "iac-guardrails" / "scripts" / "check_iac_policies.py"
    assert script.stat().st_size < 20 * 1024
    with tempfile.TemporaryDirectory() as tmp:
        isolated = Path(tmp) / "check_iac_policies.py"
        isolated.write_text(script.read_text(encoding="utf-8"), encoding="utf-8")
        passing = subprocess.run(
            [sys.executable, str(isolated), str(REPO / "fixtures" / "passing"), "--format", "json"],
            check=False,
            capture_output=True,
            text=True,
        )
        failing = subprocess.run(
            [sys.executable, str(isolated), str(REPO / "fixtures" / "failing"), "--format", "sarif"],
            check=False,
            capture_output=True,
            text=True,
        )
    assert passing.returncode == 0, passing.stdout + passing.stderr
    assert failing.returncode == 2, failing.stdout + failing.stderr
    assert '"version": "2.1.0"' in failing.stdout
