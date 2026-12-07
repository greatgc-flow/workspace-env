import hashlib
import json
import os
from pathlib import Path

import pytest

import context_budget


@pytest.fixture
def handoff(tmp_path, monkeypatch):
    path = tmp_path / "lanes" / "handoff.md"
    path.parent.mkdir()
    monkeypatch.setattr(context_budget, "HANDOFF_PATH", path)
    return path


def test_clear_injects_fresh_handoff_once(handoff, capsysbinary, monkeypatch):
    settings = json.loads((Path(__file__).resolve().parents[1] / "settings.json").read_text(encoding="utf-8"))
    sessions = settings["hooks"]["SessionStart"]
    assert [(entry.get("matcher"), hook["command"]) for entry in sessions for hook in entry["hooks"]
            if hook["command"].endswith('context_budget.py" handoff')] == [
        ("clear", 'python "$CLAUDE_PROJECT_DIR/.claude/hooks/context_budget.py" handoff'),
    ]

    contents = "Resume the handoff. 계속".encode()
    handoff.write_bytes(contents)
    monkeypatch.setattr(context_budget, "time", lambda: handoff.stat().st_mtime + 12 * 60 * 60)
    context_budget.inject_handoff()
    assert capsysbinary.readouterr().out == contents
    digest = hashlib.sha256(contents).hexdigest()
    assert (handoff.parent / ".handoff_consumed" / digest).is_file()

    context_budget.inject_handoff()
    assert capsysbinary.readouterr().out == b""
    handoff.write_bytes(b"Next handoff")
    context_budget.inject_handoff()
    assert capsysbinary.readouterr().out == b"Next handoff"


def test_stale_handoff_is_skipped(handoff, capsysbinary, monkeypatch):
    handoff.write_text("Old handoff", encoding="utf-8")
    os.utime(handoff, (1_000_000, 1_000_000))
    monkeypatch.setattr(context_budget, "time", lambda: 1_000_000 + 12 * 60 * 60 + 1)
    context_budget.inject_handoff()
    assert capsysbinary.readouterr().out == b""
    assert not (handoff.parent / ".handoff_consumed").exists()


def test_missing_handoff_prints_nothing(handoff, capsysbinary):
    context_budget.inject_handoff()
    assert capsysbinary.readouterr().out == b""


def test_oversized_handoff_is_truncated_with_marker(handoff, capsysbinary):
    handoff.write_bytes(("a" + "한" * 1000).encode())
    context_budget.inject_handoff()
    output = capsysbinary.readouterr().out
    assert len(output) <= 2048
    assert output.decode() == "a" + "한" * 675 + "\n[Handoff truncated]\n"
