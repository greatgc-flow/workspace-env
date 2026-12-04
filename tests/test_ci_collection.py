import re
import shlex
from pathlib import Path


def test_ci_collects_hidden_hook_tests():
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
    steps = re.findall(
        r"^[ \t]+(?:-[ \t]+)?run:[ \t]+(.+)$",
        workflow.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    commands = (shlex.split(step, comments=True) for step in steps)
    pytest_args = next((args[3:] for args in commands if args[:3] == ["python", "-m", "pytest"]), [])
    assert "workspace/.claude/hooks" in pytest_args
