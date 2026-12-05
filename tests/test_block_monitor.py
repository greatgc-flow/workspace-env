"""Pin the block_monitor hook: the monitor screen is blocked, `monitor abandon` cleanup is allowed."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "workspace" / ".claude" / "hooks" / "block_monitor.py"
CLI = "peerhub monitor"


@pytest.mark.parametrize(("command", "code"), [
    (CLI, 2),
    (CLI + " --json", 2),
    ("cd x && " + CLI, 2),
    (CLI + " abandon --stream s --ask rec-1", 0),
    ("echo '" + CLI + "'", 0),
])
def test_block_monitor(command: str, code: int) -> None:
    payload = json.dumps({"tool_input": {"command": command}})
    result = subprocess.run([sys.executable, str(HOOK)], input=payload, text=True, capture_output=True, check=False)
    assert result.returncode == code
