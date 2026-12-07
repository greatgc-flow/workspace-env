import io
import json
import sqlite3
import sys
from contextlib import closing, nullcontext
from unittest.mock import MagicMock, Mock

import pytest

import context_budget


def assistant(tokens):
    return json.dumps({
        "type": "assistant",
        "message": {"usage": {
            "input_tokens": 100,
            "cache_read_input_tokens": tokens - 150,
            "cache_creation_input_tokens": 50,
            "output_tokens": 10_000,
        }},
    }).encode() + b"\n"


@pytest.fixture
def run_hook(monkeypatch, capsys):
    monkeypatch.delenv("LEAD_CONTEXT_WARN", raising=False)
    monkeypatch.delenv("LEAD_CONTEXT_STOP", raising=False)
    transcript = Mock()
    monkeypatch.setattr(context_budget, "Path", Mock(return_value=transcript))
    monkeypatch.setattr(context_budget, "STATE_DIR", MagicMock())
    monkeypatch.setattr(context_budget, "closing", nullcontext)

    def run(contents, session_id="test-session"):
        if contents is not None:
            transcript.open.side_effect = None
            transcript.open.return_value = io.BytesIO(contents)
        else:
            transcript.open.side_effect = FileNotFoundError
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
            "transcript_path": "transcript.jsonl",
            "session_id": session_id,
        })))
        assert context_budget.main() is None
        output = capsys.readouterr()
        assert output.err == ""
        if not output.out:
            return None
        assert len(output.out.splitlines()) == 1
        return json.loads(output.out)["systemMessage"]

    with closing(sqlite3.connect(":memory:")) as state:
        monkeypatch.setattr(context_budget, "sqlite3", Mock(connect=Mock(return_value=state)))
        yield run


def test_below_warn_uses_latest_assistant_usage(run_hook):
    assert run_hook(assistant(180_000) + assistant(149_999)) is None


def test_warn_cooldown_is_per_session(run_hook):
    message = run_hook(assistant(150_000) + b'{"type":"user"}\n')
    assert "warning budget (150,000 tokens)" in message
    assert "write your handoff and ask the owner to run /clear" in message
    assert run_hook(assistant(150_000)) is None
    assert run_hook(assistant(169_999)) is None
    assert "170,000 tokens" in run_hook(assistant(170_000))
    assert run_hook(assistant(150_000), session_id="another-session") == message


def test_stop_message_and_cooldown(run_hook):
    assert "warning budget" in run_hook(assistant(179_999))
    assert "stop budget (180,000 tokens)" in run_hook(assistant(180_000))
    message = run_hook(assistant(180_000), session_id="at-stop")
    assert "stop budget (180,000 tokens)" in message
    assert "write your handoff and ask the owner to run /clear" in message
    assert "stop budget" in run_hook(assistant(200_000))


def test_fallbacks_match_150k_180k(run_hook):
    assert run_hook(assistant(149_999)) is None
    assert "warning budget (150,000 tokens)" in run_hook(assistant(150_000))
    assert "warning budget (179,999 tokens)" in run_hook(assistant(179_999))
    assert "stop budget (180,000 tokens)" in run_hook(assistant(180_000))


def test_custom_thresholds(run_hook, monkeypatch):
    monkeypatch.setenv("LEAD_CONTEXT_WARN", "1000")
    monkeypatch.setenv("LEAD_CONTEXT_STOP", "2000")
    assert run_hook(assistant(999)) is None
    assert "warning budget" in run_hook(assistant(1000))
    assert "stop budget" in run_hook(assistant(2000), session_id="at-stop")


@pytest.mark.parametrize("contents", [None, b"garbled JSON\n\xff\n"])
def test_missing_or_garbled_transcript_exits_silently(run_hook, contents):
    assert run_hook(contents) is None


def test_huge_transcript_reads_only_tail():
    contents = assistant(220_000) + b" " * (3 * 1024 * 1024) + b"\n" + assistant(150_000)
    with io.BytesIO(contents) as file:
        stream = MagicMock(wraps=file)
        stream.__enter__.return_value = stream
        path = Mock()
        path.open.return_value = stream

        assert context_budget.context_tokens(path) == 150_000
        stream.seek.assert_any_call(len(contents) - 2 * 1024 * 1024)
        stream.read.assert_called_once_with(2 * 1024 * 1024)


def test_usage_at_start_of_tail_is_included():
    usage = assistant(150_000)
    contents = assistant(220_000) + usage + b" " * (2 * 1024 * 1024 - len(usage))
    path = Mock()
    path.open.return_value = io.BytesIO(contents)
    assert context_budget.context_tokens(path) == 150_000
