"""Regression tests for the second review round (visibility on manual push, real-path check, whole-blob range scan,
sequencer, hash-checked staging, file modes, exact pushed commit). Values the guard flags are built from pieces."""
import json
import os
import shutil

import pytest

from conftest import GH_PRIVATE, GH_PUBLIC, NO_PUSH, es, g, make_link
from test_fixround import AT, SETTINGS, git_raw, put


# --- A. the private store's pre-push also checks the destination's visibility -------------------------
@pytest.mark.parametrize("gh", [lambda a: (0, json.dumps({"visibility": "PUBLIC"})), lambda a: (1, ""),
                                lambda a: (0, "junk")], ids=["public", "gh-fails", "bad-json"])
def test_a_a_manual_push_to_a_store_that_became_public_is_refused(ws, gh, capsys):
    rc = es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_store), "--store", "private"],
                 env=ws.env, run_gh=gh)
    assert rc == 1 and "not PRIVATE" in capsys.readouterr().err


def test_a_the_public_repository_needs_no_visibility_check(ws):
    es.public_remote_url(ws.ctx())
    calls = []
    assert es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_pub), "--store", "public"],
                   env=ws.env, run_gh=lambda a: calls.append(a) or GH_PUBLIC(a)) == 0 and calls == []


def test_a_the_installed_store_hook_refuses_when_visibility_is_not_confirmed(ws, monkeypatch):
    from test_bootstrap import REPO, bootstrap  # noqa: PLC0415
    if shutil.which("sh") is None:
        pytest.skip("no sh on PATH")
    shutil.copytree(REPO / "tools", ws.root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    assert bootstrap.main(["--root", str(ws.root), "--apply"], env=ws.env) == 0
    gh = shutil.which("gh")
    if gh:                                           # the hook must not reach a real gh: take it off PATH
        gh_dir = os.path.normcase(os.path.dirname(gh))
        keep = [d for d in os.environ["PATH"].split(os.pathsep) if os.path.normcase(d) != gh_dir]
        monkeypatch.setenv("PATH", os.pathsep.join(keep))
        if not all(shutil.which(t) for t in ("sh", "git", "python")):
            pytest.skip("gh shares a directory with the tools the hook needs")
    (ws.store / "extra.txt").write_text("x\n", "utf-8")
    g(ws.store, "add", "-A")
    g(ws.store, "commit", "-q", "-m", "hand")
    tip = g(ws.rem_store, "rev-parse", "main")
    p = git_raw(ws.store, "push", "origin", "main")
    assert p.returncode != 0 and "PRIVATE" in p.stderr
    assert g(ws.rem_store, "rev-parse", "main") == tip


# --- B. in-tree check by resolved real path ----------------------------------------------------------
def test_b_a_junction_leading_into_the_public_tree_is_refused(ws, tmp_path):
    (ws.root / ".claude").mkdir()
    put(ws.root / ".claude" / "settings.json", '{"a": 1}')
    alias = tmp_path / "external-config"
    make_link(alias, ws.root / ".claude")                        # outside the root by name, inside by resolution
    ctx = es.load_ctx(ws.root, dict(ws.env, CLAUDE_CONFIG_DIR=str(alias)), GH_PRIVATE)
    with pytest.raises(es.EnvError, match="public tree"):
        es.reconcile_all(ctx)
    assert not ws.tpl(*SETTINGS).exists()
    assert json.loads((ws.root / ".claude" / "settings.json").read_text("utf-8")) == {"a": 1}


def test_b_a_junction_to_somewhere_outside_the_tree_is_fine(ws, tmp_path):
    alias = tmp_path / "external-config"
    make_link(alias, ws.cfg)
    put(ws.cfg / "settings.json", '{"a": 1}')
    ctx = es.load_ctx(ws.root, dict(ws.env, CLAUDE_CONFIG_DIR=str(alias)), GH_PRIVATE)
    assert any(r.action == "capture" for r in es.reconcile_all(ctx))


# --- C. the range guard scans whole blobs, not patch lines -------------------------------------------
def test_c_the_reviewers_plus_plus_line_in_a_merge_resolution_is_caught(ws):
    base = g(ws.root, "rev-parse", "HEAD")
    g(ws.root, "checkout", "-q", "-b", "side")
    put(ws.root / "f.txt", "side\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "side")
    g(ws.root, "checkout", "-q", "main")
    put(ws.root / "f.txt", "main\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "main")
    assert git_raw(ws.root, "merge", "--no-commit", "--no-ff", "side").returncode != 0
    put(ws.root / "f.txt", "++ owner" + AT + "example.test\n")          # a patch line "+++ ..." for the old parser
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "merge")
    found = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ws.ctx(), "public", True))
    assert any(f.kind == "email" for f in found)


def test_c_the_full_content_of_a_changed_blob_is_scanned(ws):
    put(ws.root / "doc.txt", "contact " + "someone" + AT + "example.org\nline 2\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "one")
    first = g(ws.root, "rev-parse", "HEAD")
    put(ws.root / "doc.txt", "contact " + "someone" + AT + "example.org\nline 2 changed\n")   # the address is not in the patch
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "two")
    found = es.guard_range(ws.root, first + "..HEAD", es.make_scanner(ws.ctx(), "public", True))
    assert any(f.kind == "email" and "doc.txt" in f.where for f in found)


def test_c_deleted_files_and_the_root_commit_are_handled(ws):
    first = g(ws.root, "rev-list", "--max-parents=0", "HEAD")
    put(ws.root / "gone.txt", "x\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "add")
    g(ws.root, "rm", "-q", "gone.txt")
    g(ws.root, "commit", "-q", "-m", "remove")
    scan = es.make_scanner(ws.ctx(), "public", True)
    assert es.guard_range(ws.root, "HEAD", scan) == []
    assert es.changed_paths(ws.root, first)                       # the initial commit lists its files


def test_c_there_is_no_patch_parser_left():
    import inspect  # noqa: PLC0415
    assert "patch" not in inspect.signature(es.log_commits).parameters
    assert "+++ " not in inspect.getsource(es.guard_range)


# --- D. a sequence of cherry-picks ---------------------------------------------------------------------
def test_d_a_paused_multi_commit_cherry_pick_stops_the_cycle(ws, capsys):
    g(ws.root, "checkout", "-q", "-b", "side")
    put(ws.root / "README.md", "side one\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "A")
    put(ws.root / "other.txt", "two\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "B")
    g(ws.root, "checkout", "-q", "main")
    put(ws.root / "README.md", "main version\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "main readme")
    head = g(ws.root, "rev-parse", "HEAD")
    p = git_raw(ws.root, "cherry-pick", "--no-commit", "side~1", "side")
    assert p.returncode != 0 and (ws.root / ".git" / "sequencer").exists()
    assert es.op_in_progress(ws.root)
    put(ws.root / "AGENTS.md", "# agents\nedited mid-sequence\n")
    ws.hook("stop", push=NO_PUSH)
    assert "is in progress" in capsys.readouterr().out
    assert g(ws.root, "rev-parse", "HEAD") == head


# --- E. staging by recorded hash -------------------------------------------------------------------------
def pending(ws):
    return json.loads((ws.root / ".envsync" / "pending.json").read_text("utf-8"))


def test_e_a_hand_edit_after_the_capture_is_left_unstaged_and_reported(ws, capsys):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "captured\n")
    assert es.main(["--root", str(ws.root), "capture", "claude-memory"], env=ws.env, run_gh=GH_PRIVATE) == 0
    assert pending(ws) == {"files/claude-memory/a.md": es.sha(b"captured\n")}      # the recorded hash
    put(ws.tpl("claude-memory", "a.md"), "hand edit of the template\n")             # live stays as it was
    capsys.readouterr()
    ws.hook("stop", push=NO_PUSH)
    out = capsys.readouterr().out
    assert "changed after the capture" in out and "files/claude-memory/a.md" in out
    assert g(ws.store, "log", "-1", "--format=%s") == "init"
    assert "a.md" in g(ws.store, "status", "--porcelain", "-uall")                  # left for the owner
    assert pending(ws) == {}


def test_e_the_pending_entry_survives_a_blocked_commit_and_is_cleared_by_a_good_one(ws, capsys):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "mail " + "someone" + AT + "example.org\n")
    ws.hook("stop", push=NO_PUSH)
    assert "guard blocked" in capsys.readouterr().out
    assert list(pending(ws)) == ["files/claude-memory/a.md"]                         # kept for the retry
    put(mem / "a.md", "clean\n")
    ws.hook("stop", push=NO_PUSH)
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD") == "files/claude-memory/a.md"
    assert pending(ws) == {}


def test_e_a_captured_deletion_is_recorded_and_committed(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    ws.hook("stop", push=NO_PUSH)
    (mem / "a.md").unlink()
    ws.hook("stop", push=NO_PUSH)
    assert "a.md" not in g(ws.store, "ls-tree", "-r", "--name-only", "HEAD")
    assert pending(ws) == {}


# --- F. file modes ------------------------------------------------------------------------------------------
def test_f_a_new_file_is_never_widened_to_0644(tmp_path, monkeypatch):
    calls = []
    real = os.chmod
    monkeypatch.setattr(es.os, "chmod", lambda p, m, *a, **k: calls.append(m) or real(p, m, *a, **k))
    tmp = es.make_tmp(tmp_path / "new.json", b"{}")
    assert tmp.exists() and 0o644 not in calls


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_f_posix_new_live_files_are_private_and_existing_modes_are_kept(ws):
    old = os.umask(0)
    try:
        put(ws.tpl(*SETTINGS), '{"a": 1}')
        es.reconcile_all(ws.ctx())
        live = ws.cfg / "settings.json"
        assert live.stat().st_mode & 0o077 == 0
        live.chmod(0o640)
        put(ws.tpl(*SETTINGS), '{"a": 2}')
        es.reconcile_all(ws.ctx())
        assert live.stat().st_mode & 0o777 == 0o640 and json.loads(live.read_text("utf-8")) == {"a": 2}
    finally:
        os.umask(old)


# --- G. the tracking ref is the commit that was pushed ---------------------------------------------------------
def test_g_a_commit_made_during_the_push_is_not_marked_as_pushed(ws, monkeypatch):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    tip = g(ws.store, "rev-parse", "HEAD")
    pushes = []
    real = es.git

    def racing(repo, *args, **kw):
        r = real(repo, *args, **kw)
        if args and args[0] == "push":
            pushes.append(args)
            put(ws.store / "late.txt", "a hand commit that lands right after the push started\n")
            g(ws.store, "add", "-A")
            g(ws.store, "commit", "-q", "-m", "late hand commit")
        return r

    monkeypatch.setattr(es, "git", racing)
    assert es.push_repo(ws.ctx(), "private") == (True, "pushed")
    assert pushes[0][-1] == f"{tip}:refs/heads/main"                                 # an explicit commit id
    assert g(ws.store, "rev-parse", "origin/main") == tip != g(ws.store, "rev-parse", "HEAD")
    assert g(ws.rem_store, "rev-parse", "main") == tip
    assert g(ws.store, "rev-list", "--count", "origin/main..HEAD") == "1"            # still outgoing
