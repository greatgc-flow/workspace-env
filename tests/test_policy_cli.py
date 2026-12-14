"""Policy CLI integration against a local commit with no user or network dependencies."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import g, WS
import policy

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def ws(tmp_path):
    workspace = WS(tmp_path)
    (workspace.root / "env").mkdir(parents=True)
    (workspace.root / "env/manifest.toml").write_text('schema = 1\nworkspace = ".."\n', "utf-8")
    g(workspace.root, "init", "-q")
    return workspace


@pytest.fixture
def cli(ws, capsys):
    for name in ("shared/catalog.toml", "shared/lessons.toml", "docs/working-instructions.md"):
        target = ws.root / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes((REPO / name).read_bytes())
    g(ws.root, "add", "shared", "docs")
    g(ws.root, "commit", "-m", "policy")
    (ws.workspace / "alpha").mkdir()

    def run(*args, code=0):
        rc = policy.main(["--root", str(ws.root), *map(str, args)])
        output = capsys.readouterr().out
        assert rc == code, output
        data = json.loads(output)
        assert data["schema"] == 1 and (data["operation"] == args[0] or code == 2)
        return data

    return run


def test_onboard_preview_then_repeat(cli, ws):
    options = ["--project", "alpha", "--case", "A", "--require", "unit"]
    preview = cli("plan", *options)
    assert not (ws.root / ".envsync").exists()
    applied = cli("apply", "--plan-id", preview["plan_id"], *options)
    assert applied["policy_commit"] == g(ws.root, "rev-parse", "HEAD")
    assert not cli("install", *options)["changed"]
    assert not list((ws.workspace / "alpha").iterdir())
    assert cli("brief", "--project", "alpha")["brief_digest"]
    assert cli("explain", "--condition", "version-mismatch")["result"]


def test_direct_process(cli, ws):
    cli("install", "--project", "alpha", "--case", "A")
    process = subprocess.run([sys.executable, REPO / "tools/policy.py", "--root", ws.root, "brief", "--text"],
                             cwd=ws.workspace / "alpha", capture_output=True)
    assert process.returncode == 0, process.stdout
    assert g(ws.root, "rev-parse", "HEAD") in process.stdout.decode("utf-8")


def test_defaults_and_bad_inputs(cli, ws):
    cli("install")
    assert cli("lint")["policy_commit"] == g(ws.root, "rev-parse", "HEAD")
    cli("install", "--project", "../escape", code=2)
    cli("plan", "--project", "alpha", "--route", "bad", code=2)
    cli("check", "--event", "finish", code=2)
    assert cli("brief", "--case", "A")["target"]["project"] == ws.root.name
    path = ws.base / "input.json"
    path.write_text("sensitive-value", "utf-8")
    assert "sensitive-value" not in str(cli("check", "--event", "finish", "--evidence", path, code=2))


def test_stateless_does_not_claim_install(cli, ws):
    brief = cli("brief", "--source", "--case", "common")
    assert brief["stateless"] and not brief["changed"]
    reminder = cli("brief", "--source", "--case", "common", "--known-brief-digest", brief["brief_digest"])
    assert reminder["compact"] and reminder["byte_count"] < brief["byte_count"]
    assert not cli("brief", "--source", "--case", "A", "--known-brief-digest", brief["brief_digest"])["compact"]
    assert "OVER_BUDGET" in cli("brief", "--source", "--case", "A", "--budget", "80", code=3)["reasons"]
    assert "CLASSIFICATION_PENDING" in cli("brief", "--source", code=3)["reasons"]
    report = ws.base / "report.json"
    report.write_text(json.dumps(dict(contract=dict(candidate="v"), report=dict(claim="PASS"))), "utf-8")
    cli("check", "--source", "--event", "finish", "--evidence", report, code=2)
    failed = cli("check", "--source", "--event", "finish", "--require", "unit", "--evidence", report)
    assert failed["result"] == "FAIL" and failed["stateless"]
    assert not (ws.root / ".envsync").exists()

    cli("install", "--case", "common")
    assert cli("brief")["brief_digest"] != brief["brief_digest"]


def test_uninstall_round_trip(cli, ws):
    empty = cli("uninstall")
    assert not empty["applied"] and empty["remove"] == [] and empty["kept"] == []
    assert not (ws.root / ".envsync").exists()
    cli("install")
    dry = cli("uninstall")
    assert not dry["applied"] and ".envsync/policy" in dry["remove"]
    assert (ws.root / ".envsync/policy/active.json").exists()
    cli("uninstall", "--apply")
    assert not (ws.root / ".envsync").exists()
    cli("install")


def test_uninstall_keeps_other_envsync_state(cli, ws):
    cli("install")
    (ws.root / ".envsync/state.json").write_text("{}", "utf-8")
    data = cli("uninstall", "--apply")
    assert ".envsync" in data["kept"] and ".envsync/lock" in data["kept"]
    assert (ws.root / ".envsync/state.json").exists() and not (ws.root / ".envsync/policy").exists()


def test_uninstall_removes_lock_only_envsync(cli, ws):
    (ws.root / ".envsync").mkdir()
    (ws.root / ".envsync/lock").write_bytes(b"")
    data = cli("uninstall", "--apply")
    assert ".envsync/lock" in data["remove"] and ".envsync" in data["remove"]
    assert not (ws.root / ".envsync").exists()


def test_default_enrollment_survives_expansion(cli, ws):
    cli("install")
    target = ["--project", ws.root.name, "--case", "A"]
    initial = cli("brief", *target)
    manifest = ws.root / "env/manifest.toml"
    with manifest.open("a", encoding="utf-8") as stream:
        stream.write('[[repo]]\npath = "alpha"\n')
    assert "UNENROLLED" in cli("status", code=3)["reasons"]
    cli("install", "--project", "alpha", "--case", "B")
    assert cli("brief", *target)["brief_digest"] == initial["brief_digest"]
    assert cli("status", code=3)["counts"]["installed"] == 2
    assert "CASE B" in cli("brief", "--project", "alpha")["text"]


def test_withdrawn_release_blocks_source_and_exposes_rollback_target(cli, ws):
    current = cli("install")
    path = ws.root / ".envsync/policy/subscription.toml"
    path.write_text(f'withdrawn=["{current["policy_commit"]}"]\n' + path.read_text("utf-8"), "utf-8")
    assert cli("brief", "--source", "--case", "A", code=1)["reasons"] == ["WITHDRAWN"]
    status = cli("status", code=1)
    assert status["activation_id"] == current["activation_id"]
    assert status["policy_digest"] == current["policy_digest"]
    assert status["counts"]["installed"] == 0
