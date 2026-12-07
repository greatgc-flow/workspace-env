"""Pin the session_hygiene hook: peerhub version drift warning and quiet fallbacks."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

from conftest import g

HOOK = Path(__file__).resolve().parents[1] / "workspace" / ".claude" / "hooks" / "session_hygiene.py"


def _load_hook():
    spec = importlib.util.spec_from_file_location("session_hygiene", HOOK)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_peerhub_repo(ws: Path, tags: tuple[str, ...]) -> Path:
    repo = ws / "peerhub"
    repo.mkdir(parents=True)
    g(repo, "init", "-b", "main")
    g(repo, "commit", "--allow-empty", "-m", "init")
    for tag in tags:
        g(repo, "tag", tag)
    return repo


def _setup_hook_env(monkeypatch, sh, ws: Path, version_out: str | None) -> None:
    monkeypatch.setattr(sh, "WORKSPACE", ws)
    monkeypatch.setattr(sh, "LEDGER", ws / "workspace-env" / "docs" / "owner-requests.md")
    monkeypatch.setattr(sh, "TMP", ws / "_inbox" / "tmp")
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["peerhub", "--version"]:
            if version_out is None:
                raise FileNotFoundError("peerhub")
            return subprocess.CompletedProcess(cmd, 0, stdout=version_out, stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(sh.subprocess, "run", fake_run)


def test_peerhub_lag_prints_line(tmp_path: Path, monkeypatch, capsys) -> None:
    sh = _load_hook()
    ws = tmp_path / "ws"
    _make_peerhub_repo(ws, ("v0.9.0", "v0.31.0", "v0.33.0"))
    _setup_hook_env(monkeypatch, sh, ws, "peerhub, version 0.31.0\n")

    sh.main()
    out = capsys.readouterr().out
    expected = (
        "- peerhub installed 0.31.0 < released 0.33.0: "
        "upgrade when no asks run (peerhub diag running), then python -m pip install -U peerhub==0.33.0"
    )
    assert expected in out.splitlines()


@pytest.mark.parametrize("version_out", ["peerhub 0.33.0\n", "peerhub 0.34.0\n"])
def test_peerhub_equal_or_newer_prints_nothing(tmp_path: Path, monkeypatch, capsys, version_out: str) -> None:
    sh = _load_hook()
    ws = tmp_path / "ws"
    _make_peerhub_repo(ws, ("v0.31.0", "v0.33.0"))
    _setup_hook_env(monkeypatch, sh, ws, version_out)

    sh.main()
    assert capsys.readouterr().out == ""


def test_peerhub_missing_checkout_prints_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    sh = _load_hook()
    ws = tmp_path / "ws"
    ws.mkdir()
    _setup_hook_env(monkeypatch, sh, ws, "peerhub 0.31.0\n")

    sh.main()
    assert capsys.readouterr().out == ""


def test_peerhub_missing_binary_prints_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    sh = _load_hook()
    ws = tmp_path / "ws"
    _make_peerhub_repo(ws, ("v0.33.0",))
    _setup_hook_env(monkeypatch, sh, ws, None)

    sh.main()
    assert capsys.readouterr().out == ""
