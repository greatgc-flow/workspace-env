"""Regression tests for the third review round (text-only public paths, pinned tracking ref, amended commits, tags,
fast-forward over local files, owner-only state). Values the guard flags are built from pieces."""
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from conftest import NO_PUSH, NOREPLY, es, g
from test_fixround import AT, SETTINGS, git_raw, put

ADDR = "owner" + AT + "example.test"


# --- 1. public paths must be UTF-8 text ------------------------------------------------------------------
@pytest.mark.parametrize("data", [("# agents\n" + ADDR + "\n").encode("utf-16"), b"caf\xe9 " + ADDR.encode() + b"\n",
                                  b"ok\0" + ADDR.encode() + b"\n"], ids=["utf-16", "invalid-utf-8", "nul"])
def test_c_non_text_public_files_are_findings_in_every_guard_mode(ws, data, capsys):
    base = g(ws.root, "rev-parse", "HEAD")
    put(ws.root / "AGENTS.md", data)
    assert es.main(["--root", str(ws.root), "guard", "--generic", str(ws.root / "AGENTS.md")], env=ws.env) == 1
    assert "non-text" in capsys.readouterr().err
    g(ws.root, "add", "-A")
    assert es.main(["--root", str(ws.root), "guard", "--staged", "--generic"], env=ws.env) == 1
    g(ws.root, "commit", "-q", "-m", "binary")
    found = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ws.ctx(), "public", True))
    assert any(f.kind == "non-text" for f in found)
    assert es.main(["--root", str(ws.root), "guard", "--all", "--generic"], env=ws.env) == 1


def test_c_the_stop_cycle_refuses_a_utf16_public_file(ws, capsys):
    put(ws.root / "AGENTS.md", ("# agents\n" + ADDR + "\n").encode("utf-16"))
    ws.hook("stop", push=NO_PUSH)
    out = capsys.readouterr().out
    assert "guard blocked" in out and "non-text" in out
    assert g(ws.root, "log", "-1", "--format=%s") == "init"


def test_c_private_store_scanning_keeps_skipping_binary_data(ws):
    scan = es.make_scanner(ws.ctx(), "private", False)
    assert es.scan_content(b"a\0b", "t", scan) == []
    assert [f.kind for f in es.scan_content(b"a\0b", "t", es.make_scanner(ws.ctx(), "public", True))] == ["non-text"]
    assert es.scan_content("plain ✓ text".encode(), "t", es.make_scanner(ws.ctx(), "public", True)) == []


# --- 2. the tracking ref of the branch that was pushed ---------------------------------------------------------
def test_g_a_branch_switch_during_the_push_does_not_move_the_other_branchs_ref(ws, monkeypatch):
    g(ws.store, "branch", "topic")
    g(ws.store, "push", "-q", "-u", "origin", "topic")
    topic_before = g(ws.store, "rev-parse", "origin/topic")
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    tip = g(ws.store, "rev-parse", "HEAD")
    real = es.git

    def switching(repo, *args, **kw):
        r = real(repo, *args, **kw)
        if args and args[0] == "push":
            g(ws.store, "checkout", "-q", "topic")                 # the owner switches branches mid-push
        return r

    monkeypatch.setattr(es, "git", switching)
    assert es.push_repo(ws.ctx(), "private") == (True, "pushed")
    assert g(ws.store, "rev-parse", "refs/remotes/origin/main") == tip
    assert g(ws.store, "rev-parse", "origin/topic") == topic_before


# --- 3. an amended automatic commit loses push approval ---------------------------------------------------------
def test_amend_public_commit_with_a_file_outside_public_auto_is_not_pushed(ws):
    put(ws.root / "CLAUDE.md", "# rules\nmore\n")
    ws.hook("stop", push=NO_PUSH)
    tip = g(ws.rem_pub, "rev-parse", "main")
    put(ws.root / "draft.txt", "private draft prose\n")
    g(ws.root, "add", "draft.txt")
    g(ws.root, "commit", "-q", "--amend", "--no-edit")             # subject and trailer stay those of the auto commit
    ok, msg = es.push_repo(ws.ctx(), "public")
    assert ok is False and "may not commit" in msg and "draft.txt" in msg
    assert g(ws.rem_pub, "rev-parse", "main") == tip


def test_amend_store_commit_with_a_file_outside_files_is_not_pushed(ws):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    tip = g(ws.rem_store, "rev-parse", "main")
    put(ws.store / "README.md", "hand prose\n")
    g(ws.store, "add", "README.md")
    g(ws.store, "commit", "-q", "--amend", "--no-edit")
    ok, msg = es.push_repo(ws.ctx(), "private")
    assert ok is False and "may not commit" in msg and "README.md" in msg
    assert g(ws.rem_store, "rev-parse", "main") == tip


# --- 4. tags --------------------------------------------------------------------------------------------------------
def test_the_automatic_push_never_follows_tags(ws, monkeypatch):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    seen = []
    real = es.git
    monkeypatch.setattr(es, "git", lambda repo, *a, **k: (seen.append(a) if a and a[0] == "push" else None) or real(repo, *a, **k))
    assert es.push_repo(ws.ctx(), "private")[0] is True
    assert "--no-follow-tags" in seen[0]


def test_an_annotated_tag_message_is_scanned(ws, capsys):
    g(ws.root, "tag", "-a", "-m", "release for " + ADDR, "t1")
    assert es.main(["--root", str(ws.root), "guard", "--range", "t1", "--generic"], env=ws.env) == 1
    assert "tag" in capsys.readouterr().err


def test_an_annotated_tag_with_a_real_tagger_identity_is_refused(ws, monkeypatch):
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "real.person" + AT + "example.org")
    g(ws.root, "tag", "-a", "-m", "clean message", "t2")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", NOREPLY)
    found = es.guard_range(ws.root, "t2", es.make_scanner(ws.ctx(), "public", True))
    assert any(f.kind == "identity" and f.where.startswith("tag ") for f in found)


def test_the_installed_pre_push_hook_blocks_a_followed_tag(ws):
    from test_bootstrap import REPO, bootstrap  # noqa: PLC0415
    if shutil.which("sh") is None:
        pytest.skip("no sh on PATH")
    shutil.copytree(REPO / "tools", ws.root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    assert bootstrap.main(["--root", str(ws.root), "--apply"], env=ws.env) == 0
    put(ws.root / "n.txt", "clean\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "clean commit")
    g(ws.root, "tag", "-a", "-m", "leak " + ADDR, "t3")
    p = git_raw(ws.root, "-c", "push.followTags=true", "push", "origin", "main")
    assert p.returncode != 0
    assert g(ws.rem_pub, "tag", "--list") == "" and g(ws.rem_pub, "rev-parse", "main") != g(ws.root, "rev-parse", "HEAD")


# --- 5. a fast-forward never overwrites local untracked or ignored files -------------------------------------------
def test_fast_forward_stops_before_overwriting_an_ignored_local_file(ws, tmp_path, capsys):
    notes = ws.root / "CLAUDE.local.md"
    (ws.root / ".git" / "info" / "exclude").write_text("CLAUDE.local.md\n", "utf-8")
    put(notes, "the only copy of my notes\n")
    other = tmp_path / "other-public"
    subprocess.run(["git", "clone", "-q", str(ws.rem_pub), str(other)], check=True, capture_output=True)
    put(other / "CLAUDE.local.md", "tracked upstream now\n")
    g(other, "add", "-A")
    g(other, "commit", "-q", "-m", "start tracking")
    g(other, "push", "-q")
    head = g(ws.root, "rev-parse", "HEAD")
    ws.hook("session-start", push=NO_PUSH)
    out = capsys.readouterr().out
    assert "would overwrite" in out and "CLAUDE.local.md" in out
    assert notes.read_text("utf-8") == "the only copy of my notes\n"
    assert g(ws.root, "rev-parse", "HEAD") == head


def test_fast_forward_still_works_without_a_clash(ws, tmp_path):
    other = tmp_path / "other-public"
    subprocess.run(["git", "clone", "-q", str(ws.rem_pub), str(other)], check=True, capture_output=True)
    put(other / "new.txt", "x\n")
    g(other, "add", "-A")
    g(other, "commit", "-q", "-m", "more")
    g(other, "push", "-q")
    assert es.fetch_ff(ws.root) == ("ok", "")
    assert (ws.root / "new.txt").exists()


# --- 6. owner-only state ------------------------------------------------------------------------------------------------
def test_state_directories_are_created_0700_and_private_files_0600(tmp_path, monkeypatch):
    modes, opened = [], []
    real_mkdir, real_open = pathlib.Path.mkdir, os.open

    def mkdir(self, mode=0o777, parents=False, exist_ok=False):
        modes.append((self.name, mode))
        return real_mkdir(self, mode=mode, parents=parents, exist_ok=exist_ok)

    monkeypatch.setattr(pathlib.Path, "mkdir", mkdir)
    monkeypatch.setattr(os, "open", lambda p, flags, mode=0o777, **k: opened.append(mode) or real_open(p, flags, mode, **k))
    d = tmp_path / ".envsync" / "backups" / "stamp" / "entry"
    es.mkdir_for(d)
    es.write_private(d / "f", b"x")
    assert [n for n, _ in modes] == [".envsync", "backups", "stamp", "entry"]
    assert {m for _, m in modes} == {0o700} and opened == [0o600]
    modes.clear()
    es.mkdir_for(tmp_path / "ordinary" / "dir")                      # outside .envsync: nothing is tightened
    assert {m for _, m in modes} <= {0o777}


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_posix_envsync_backups_and_conflicts_are_owner_only_under_umask_022(ws):
    old = os.umask(0o022)
    try:
        live = ws.cfg / "settings.json"
        put(live, '{"a": 1, "b": 1}')
        es.reconcile_all(ws.ctx())
        put(ws.tpl(*SETTINGS), '{"a": 2, "b": 1}')
        es.reconcile_all(ws.ctx())                                    # apply: a backup is written
        put(ws.tpl(*SETTINGS), '{"a": 3, "b": 1}')
        put(live, '{"a": 1, "b": 2}')
        es.reconcile_all(ws.ctx())                                    # conflict copies
        env = ws.root / ".envsync"
        assert env.stat().st_mode & 0o777 == 0o700
        files = [p for p in env.rglob("*") if p.is_file()]
        assert files and all(p.stat().st_mode & 0o077 == 0 for p in files)
        assert all(p.stat().st_mode & 0o077 == 0 for p in env.rglob("*") if p.is_dir())
    finally:
        os.umask(old)
