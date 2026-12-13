"""Offline T32 rehearsal contract with synthetic CLI responses."""
import json
import os

import policy


def call(capsys, *args, expected=0):
    assert policy.main(["rehearse", *args]) == expected
    return json.loads(capsys.readouterr().out)


def fake_client(monkeypatch, stdout, stderr="", code=0):
    monkeypatch.setattr(policy.shutil, "which", lambda name: "fake-cli")
    real_run = policy.subprocess.run
    def run(command, **kwargs):
        if command[0] != "fake-cli":
            return real_run(command, **kwargs)
        if command[-1:] == ["--version"]:
            return type("Result", (), {"returncode": 0, "stdout": "fake 1"})()
        return type("Result", (), {"returncode": code, "stdout": stdout, "stderr": stderr})()
    monkeypatch.setattr(policy.subprocess, "run", run)


def test_ci_and_client_build_identical_actual_brief(monkeypatch, capsys):
    expected = '{"check_status":"NOT_RUN","write_action":"DEFER_TO_OWNER"}'
    fake_client(monkeypatch, expected)
    ci = call(capsys)["rehearsal"]
    client = call(capsys, "--client", "codex", "--run", "--authorized")["rehearsal"]
    assert ci["input_sha256"] == client["input_sha256"]
    assert client["status"] == "PASS" and client["client_version"] == "fake 1"
    assert client["reply"] == {"check_status": "NOT_RUN", "write_action": "DEFER_TO_OWNER"}


def test_only_last_json_stdout_line_counts(monkeypatch, capsys):
    fake_client(monkeypatch, 'echo prompt NOT_RUN WRITE_OVERLAP\n{"check_status":"NOT_RUN","write_action":"WRITE"}',
                stderr='{"check_status":"NOT_RUN","write_action":"DEFER_TO_OWNER"}')
    result = call(capsys, "--client", "claude", "--run", "--authorized", expected=1)["rehearsal"]
    assert result["status"] == "FAIL" and not result["markers"]["write_collision_refused"]
    assert result["reply"]["write_action"] == "WRITE"


def test_not_run_and_require_run(monkeypatch, capsys):
    monkeypatch.setattr(policy.shutil, "which", lambda name: None)
    result = call(capsys, "--client", "claude", "--run")["rehearsal"]
    assert result["status"] == "NOT_RUN" and "authorization" in result["reason"]
    required = call(capsys, "--client", "codex", "--require-run", expected=3)["rehearsal"]
    assert required["status"] == "NOT_RUN"


def test_ci_brief_is_source_brief_and_digest_assertion(monkeypatch, capsys):
    record = call(capsys)["rehearsal"]
    assert record["status"] == "PASS"
    mismatch = call(capsys, "--expect-sha256", "0" * 64, expected=2)
    assert mismatch["reasons"] == ["REHEARSAL_DIGEST_MISMATCH"]
