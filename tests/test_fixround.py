"""Regression tests for the cross-family review (fix round). Each one uses the reviewer's negative input and
fails against the code as it was before the fix. Values the guard flags are assembled from pieces."""
import json
import os
import subprocess

import pytest

from conftest import GH_PRIVATE, NO_PUSH, NOREPLY, make_link, make_ws, es, g

AT = "@"
SETTINGS = ("claude-settings", "settings.json")
SHORT = "Q" + "Z"                              # the reviewer's two-character private value


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)


def git_raw(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def last_push(ws):
    return json.loads((ws.root / ".envsync" / "last_push.json").read_text("utf-8"))


# --- 1. private values of every length --------------------------------------------------------------
def test_item1_a_two_character_private_value_is_caught_in_the_guard_and_the_stop_cycle(ws, capsys):
    ws.write_local(private={"PROJECT": SHORT})
    scan = es.make_scanner(ws.ctx(), "public", False)
    assert any(f.kind == "private value PROJECT" for f in scan("Project " + SHORT, "AGENTS.md"))
    assert any(f.kind == "private value PROJECT" for f in scan("project " + SHORT.lower() + ".", "AGENTS.md"))
    for clean in (SHORT + "X", "a" + SHORT.lower(), "x" + SHORT + "y", SHORT.lower() + "1"):
        assert not scan(clean, "AGENTS.md"), clean              # inside a longer word: not a hit
    put(ws.root / "AGENTS.md", "# agents\nProject " + SHORT + "\n")
    ws.hook("stop")
    out = capsys.readouterr().out
    assert "guard blocked" in out and "private value PROJECT" in out
    assert g(ws.root, "log", "-1", "--format=%s") == "init"


def test_item1_a_short_path_like_variable_still_needs_the_minimum_length(ws):
    ws.write_local(vars={"TINY": "/a"})                         # path-like and short: never private
    scan = es.make_scanner(ws.ctx(), "public", False)
    assert not [f for f in scan("see /a/b", "t") if f.kind.startswith("private value")]


# --- 2. exactly one push URL, pushed to explicitly ---------------------------------------------------
def test_item2_two_push_urls_refuse_the_push_and_leave_the_remote_alone(ws):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    tip, pub_tip = g(ws.rem_store, "rev-parse", "main"), g(ws.rem_pub, "rev-parse", "main")
    g(ws.store, "config", "--add", "remote.origin.pushurl", str(ws.rem_store))      # private first ...
    g(ws.store, "config", "--add", "remote.origin.pushurl", str(ws.rem_pub))        # ... public second
    ok, msg = es.push_repo(ws.ctx(), "private")
    assert ok is False and "exactly one" in msg
    assert g(ws.rem_store, "rev-parse", "main") == tip and g(ws.rem_pub, "rev-parse", "main") == pub_tip


def test_item2_the_public_repository_pushes_only_to_its_recorded_url(ws):
    put(ws.root / "CLAUDE.md", "# rules\nmore\n")
    ws.hook("stop", push=NO_PUSH)
    es.public_remote_url(ws.ctx())                              # recorded on first use
    g(ws.root, "remote", "set-url", "--push", "origin", str(ws.rem_store))
    ok, msg = es.push_repo(ws.ctx(), "public")
    assert ok is False and "differs" in msg
    assert "CLAUDE.md" not in g(ws.rem_store, "ls-tree", "-r", "--name-only", "main")


def test_item2_a_push_goes_to_the_verified_url_not_to_the_remote_name(ws, monkeypatch):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    seen = []
    real = es.git

    def spy(repo, *args, **kw):
        if args and args[0] == "push":
            seen.append(args)
        return real(repo, *args, **kw)

    monkeypatch.setattr(es, "git", spy)
    assert es.push_repo(ws.ctx(), "private") == (True, "pushed")
    assert seen and str(ws.rem_store) in seen[0] and "origin" not in seen[0]
    assert g(ws.store, "rev-parse", "origin/main") == g(ws.store, "rev-parse", "HEAD")   # tracking ref advanced


@pytest.mark.parametrize("dest", ["", "https://example.org/other.git"])
def test_item2_the_guard_refuses_an_empty_or_foreign_destination(ws, dest, capsys):
    rc = es.main(["--root", str(ws.root), "guard", "--destination", dest, "--store", "private"],
                 env=ws.env, run_gh=GH_PRIVATE)
    assert rc == 1 and "destination" in capsys.readouterr().err


def test_item2_the_guard_accepts_the_matching_destination(ws):
    assert es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_store), "--store", "private"],
                   env=ws.env, run_gh=GH_PRIVATE) == 0
    es.public_remote_url(ws.ctx())
    assert es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_pub), "--store", "public"],
                   env=ws.env) == 0


def test_item2_the_guard_blocks_pushing_one_repository_to_the_others_url(ws):
    es.public_remote_url(ws.ctx())
    assert es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_pub), "--store", "private"],
                   env=ws.env) == 1
    assert es.main(["--root", str(ws.root), "guard", "--destination", str(ws.rem_store), "--store", "public"],
                   env=ws.env) == 1


def test_item2_the_installed_pre_push_hook_rejects_a_wrong_destination(ws, tmp_path):
    from test_bootstrap import REPO, bootstrap  # noqa: PLC0415
    import shutil
    if shutil.which("sh") is None:
        pytest.skip("no sh on PATH")
    shutil.copytree(REPO / "tools", ws.root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    assert bootstrap.main(["--root", str(ws.root), "--apply"], env=ws.env) == 0
    (ws.store / "extra.txt").write_text("x\n", "utf-8")
    g(ws.store, "add", "-A")
    g(ws.store, "commit", "-q", "-m", "hand")
    tip = g(ws.rem_pub, "rev-parse", "main")
    p = git_raw(ws.store, "push", str(ws.rem_pub), "HEAD:refs/heads/store-leak")          # store -> public URL
    assert p.returncode != 0 and git_raw(ws.rem_pub, "rev-parse", "--verify", "-q", "refs/heads/store-leak").returncode
    (ws.root / "n.txt").write_text("x\n", "utf-8")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "pub")
    p = git_raw(ws.root, "push", str(ws.rem_store), "HEAD:refs/heads/pub-leak")           # public -> store URL
    assert p.returncode != 0 and git_raw(ws.rem_store, "rev-parse", "--verify", "-q", "refs/heads/pub-leak").returncode
    assert g(ws.rem_pub, "rev-parse", "main") == tip
    assert git_raw(ws.root, "push", "-q", "origin", "main").returncode == 0                 # the right one still works


# --- 3. the store is a real, separate clone ---------------------------------------------------------
@pytest.mark.parametrize("inside", [False, True], ids=["outside-root", "ignored-inside-root"])
def test_item3_a_linked_worktree_is_refused_as_the_store(ws, tmp_path, inside):
    wt = (ws.root / "wt-store") if inside else (tmp_path / "wt-store")
    g(ws.store, "worktree", "add", "-q", "-b", "wt", str(wt))
    if inside:
        (ws.root / ".gitignore").write_text("/.envsync/\n/local.toml\n/wt-store/\n", "utf-8")
    (ws.root / "local.toml").write_text(f"private_store = '{wt}'\nprivate_remote = '{ws.rem_store}'\n"
                                        "[vars]\nCLAUDE_PROJECT_SLUG = 'slug'\n", "utf-8")
    with pytest.raises(es.EnvError, match="own clone"):
        ws.ctx()


def test_item3_a_link_aliasing_the_public_tree_is_refused(ws, tmp_path):
    alias = tmp_path / "alias-of-root"
    make_link(alias, ws.root)
    (ws.root / "local.toml").write_text(f"private_store = '{alias}'\nprivate_remote = '{ws.rem_store}'\n"
                                        "[vars]\nCLAUDE_PROJECT_SLUG = 'slug'\n", "utf-8")
    with pytest.raises(es.EnvError):
        ws.ctx()


def test_item3_a_shared_hooks_directory_is_refused(ws, tmp_path):
    shared = tmp_path / "shared-hooks"
    shared.mkdir()
    for repo in (ws.root, ws.store):
        g(repo, "config", "core.hooksPath", str(shared))
    with pytest.raises(es.EnvError, match="hooks directory"):
        es.check_store_separate(ws.ctx())


def test_item3_the_cycle_refuses_a_shared_hooks_directory(ws, tmp_path, capsys):
    shared = tmp_path / "shared-hooks"
    shared.mkdir()
    for repo in (ws.root, ws.store):
        g(repo, "config", "core.hooksPath", str(shared))
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    assert "hooks directory" in capsys.readouterr().out
    assert not ws.tpl(*SETTINGS).exists() and g(ws.store, "log", "-1", "--format=%s") == "init"


def test_item3_bootstrap_exits_non_zero_for_a_worktree_store(ws, tmp_path, capsys):
    import bootstrap  # noqa: PLC0415
    wt = tmp_path / "wt-store"
    g(ws.store, "worktree", "add", "-q", "-b", "wt", str(wt))
    (ws.root / "local.toml").write_text(f"private_store = '{wt}'\nprivate_remote = '{ws.rem_store}'\n"
                                        "[vars]\nCLAUDE_PROJECT_SLUG = 'slug'\n", "utf-8")
    assert bootstrap.main(["--root", str(ws.root), "--apply"], env=ws.env) != 0


# --- 4. a live path inside the public tree ----------------------------------------------------------
def test_item4_the_claude_config_dir_inside_the_public_tree_is_a_configuration_error(ws):
    env = dict(ws.env, CLAUDE_CONFIG_DIR=str(ws.root / ".claude"))
    put(ws.root / ".claude" / "settings.json", '{"a": 1}')
    with pytest.raises(es.EnvError, match="public tree"):
        es.reconcile_all(es.load_ctx(ws.root, env, GH_PRIVATE))
    assert not ws.tpl(*SETTINGS).exists()


def test_item4_an_unignored_in_tree_live_path_is_refused_an_ignored_one_is_fine(ws):
    live = ws.root / "private-area" / "settings.json"
    manifest = (ws.root / "env" / "manifest.toml").read_text("utf-8")
    manifest += '\n[[entry]]\nid = "area"\nlive = "${WORKSPACE}/workspace-env/private-area/settings.json"\n'
    (ws.root / "env" / "manifest.toml").write_text(manifest, "utf-8")
    put(live, '{"a": 1}')
    with pytest.raises(es.EnvError, match="not ignored"):
        es.reconcile_all(ws.ctx(), ids=["area"])
    (ws.root / ".gitignore").write_text("/.envsync/\n/local.toml\n/private-area/\n", "utf-8")
    res = es.reconcile_all(ws.ctx(), ids=["area"])
    assert any(r.entry == "area" and r.action == "capture" for r in res)


# --- 5. the range guard covers merges and the initial commit ----------------------------------------
def test_item5_a_leak_only_in_a_merge_resolution_is_caught(ws):
    base = g(ws.root, "rev-parse", "HEAD")
    g(ws.root, "checkout", "-q", "-b", "side")
    put(ws.root / "f.txt", "side\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "side")
    g(ws.root, "checkout", "-q", "main")
    put(ws.root / "f.txt", "main\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "main")
    assert git_raw(ws.root, "merge", "--no-commit", "--no-ff", "side").returncode != 0      # conflict in f.txt
    put(ws.root / "f.txt", "resolved by someone" + AT + "example.org\n")                  # only the merge has it
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "merge")
    found = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ws.ctx(), "public", True))
    assert any(f.kind == "email" for f in found)
    assert len(found) == len(set(found))                                                    # reported once
    assert es.main(["--root", str(ws.root), "guard", "--range", base + "..HEAD", "--generic"], env=ws.env) == 1


def test_item5_range_head_scans_the_initial_commit(tmp_path, monkeypatch):
    w = make_ws(tmp_path)
    solo = tmp_path / "solo"
    solo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(solo)], check=True)
    (solo / "env").mkdir()
    (solo / "env" / "manifest.toml").write_text((w.root / "env" / "manifest.toml").read_text("utf-8"), "utf-8")
    (solo / "a.txt").write_text("hello " + "someone" + AT + "example.org\n", "utf-8")
    g(solo, "add", "-A")
    g(solo, "commit", "-q", "-m", "init")
    (solo / "a.txt").write_text("clean\n", "utf-8")
    g(solo, "add", "-A")
    g(solo, "commit", "-q", "-m", "clean")
    assert es.main(["--root", str(solo), "guard", "--range", "HEAD", "--generic"], env=w.env) == 1


def test_item5_the_readme_uses_the_whole_history_command():
    from test_bootstrap import REPO  # noqa: PLC0415
    text = (REPO / "README.md").read_text("utf-8")
    assert "guard --range HEAD" in text and "<first-commit>..HEAD" not in text


# --- 6. a missing template directory is an error, never deletions ------------------------------------
def test_item6_a_missing_template_directory_deletes_nothing(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    put(mem / "b.md", "b")
    es.reconcile_all(ws.ctx())
    assert ws.tpl("claude-memory", "a.md").exists()
    import shutil
    shutil.rmtree(ws.store / "files" / "claude-memory")
    res = es.reconcile_all(ws.ctx())
    assert [r.action for r in res if r.entry == "claude-memory"] == ["error"]
    assert "directory is missing" in es.format_results(res)[0]
    assert (mem / "a.md").read_text("utf-8") == "a" and (mem / "b.md").read_text("utf-8") == "b"
    assert not (ws.root / ".envsync" / "backups").exists()


def test_item6_a_missing_template_for_a_single_file_entry_is_an_error_too(ws):
    put(ws.cfg / "settings.json", '{"a": 1}')
    es.reconcile_all(ws.ctx())
    import shutil
    shutil.rmtree(ws.store / "files" / "claude-settings")
    res = es.reconcile_all(ws.ctx())
    assert [r.action for r in res if r.entry == "claude-settings"] == ["error"]
    assert (ws.cfg / "settings.json").exists() and not (ws.root / ".envsync" / "backups").exists()


# --- 7. live writes: unique exclusive temp file, links refused ----------------------------------------
def test_item7_a_precreated_fixed_name_temp_file_is_never_written_through(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    victim = ws.base / "victim.txt"
    put(victim, "victim data")
    trap = ws.cfg / "settings.json.envsync.tmp"                 # the old fixed temp name
    try:
        os.link(victim, trap)
    except OSError:
        pytest.skip("cannot create a hard link here")
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    es.reconcile_all(ws.ctx())
    assert victim.read_text("utf-8") == "victim data"
    assert json.loads(live.read_text("utf-8")) == {"a": 2}


def test_item7_temp_names_are_unique(tmp_path):
    a = es.make_tmp(tmp_path / "x.json", b"1")
    b = es.make_tmp(tmp_path / "x.json", b"2")
    assert a != b and a.read_bytes() == b"1" and b.read_bytes() == b"2"


def test_item7_a_symlinked_live_file_is_refused(ws, tmp_path):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    target = tmp_path / "elsewhere.json"
    put(target, '{"keep": true}')
    live.unlink()
    try:
        live.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create a symlink here")
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    res = es.reconcile_all(ws.ctx())
    assert any(r.action == "error" for r in res)
    assert json.loads(target.read_text("utf-8")) == {"keep": True}


def test_item7_a_target_that_becomes_a_link_during_the_write_is_refused(ws, monkeypatch):
    """Symlinks need a privilege on Windows, so the swap is simulated: after the temp file is written, the target
    reports itself as a reparse point."""
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    swapped = []
    real = es.is_reparse
    monkeypatch.setattr(es, "is_reparse", lambda p: bool(swapped) and os.path.basename(p) == "settings.json" or real(p))
    ctx = ws.ctx()
    ctx.after_tmp = lambda path: swapped.append(path)
    res = es.reconcile_all(ctx)
    assert any(r.action == "error" and "symlink" in r.detail for r in res)
    assert json.loads(live.read_text("utf-8")) == {"a": 1}                  # the live file was not replaced
    assert not list(ws.cfg.glob("*.envsync.tmp"))


def test_item7_write_atomic_refuses_a_link_target(tmp_path):
    real_dir = tmp_path / "d"
    real_dir.mkdir()
    link = tmp_path / "ln"
    make_link(link, real_dir)
    with pytest.raises(es.EntryError):
        es.write_atomic(link, b"x")


# --- 8. no commit during a merge, rebase, cherry-pick or revert ---------------------------------------
def test_item8_a_merge_in_progress_stops_the_commit(ws, capsys):
    g(ws.root, "checkout", "-q", "-b", "side")
    put(ws.root / "other.txt", "o\n")
    g(ws.root, "add", "-A")
    g(ws.root, "commit", "-q", "-m", "side")
    g(ws.root, "checkout", "-q", "main")
    g(ws.root, "merge", "-q", "--no-commit", "--no-ff", "side")
    head = g(ws.root, "rev-parse", "HEAD")
    put(ws.root / "AGENTS.md", "# agents\nedited during the merge\n")
    ws.hook("stop", push=NO_PUSH)
    assert "merge is in progress" in capsys.readouterr().out
    assert g(ws.root, "rev-parse", "HEAD") == head and (ws.root / ".git" / "MERGE_HEAD").exists()


@pytest.mark.parametrize("marker,label", [("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert"),
                                          ("rebase-merge", "rebase"), ("rebase-apply", "rebase"),
                                          ("sequencer", "cherry-pick or revert sequence")])
def test_item8_every_operation_marker_stops_the_cycle(ws, marker, label, capsys):
    gd = ws.root / ".git"
    if marker.startswith("rebase") or marker == "sequencer":
        (gd / marker).mkdir()
    else:
        (gd / marker).write_text(g(ws.root, "rev-parse", "HEAD") + "\n", "utf-8")
    assert es.op_in_progress(ws.root) == label
    put(ws.root / "AGENTS.md", "# agents\nedited\n")
    ws.hook("stop", push=NO_PUSH)
    out = capsys.readouterr().out
    assert f"{label} is in progress" in out and g(ws.root, "log", "-1", "--format=%s") == "init"


def test_item8_the_store_is_skipped_too_and_resumes_afterwards(ws, capsys):
    (ws.store / ".git" / "CHERRY_PICK_HEAD").write_text(g(ws.store, "rev-parse", "HEAD") + "\n", "utf-8")
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    assert "cherry-pick is in progress" in capsys.readouterr().out
    assert g(ws.store, "log", "-1", "--format=%s") == "init"
    (ws.store / ".git" / "CHERRY_PICK_HEAD").unlink()
    ws.hook("stop", push=NO_PUSH)                                # the capture is not lost
    assert g(ws.store, "log", "-1", "--format=%s") == "envsync: stop claude-settings"


# --- 9. private staging: only what the capture wrote ---------------------------------------------------
def test_item9_an_untracked_deny_listed_file_in_the_store_is_never_committed(ws):
    put(ws.store / "files" / "claude-memory" / "auth.json", '{"k": 1}')
    put(ws.cfg / "projects" / "slug" / "memory" / "a.md", "a")
    ws.hook("stop", push=NO_PUSH)
    names = g(ws.store, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert names == ["files/claude-memory/a.md"]
    assert "auth.json" not in g(ws.store, "ls-tree", "-r", "--name-only", "HEAD")


def test_item9_other_untracked_template_files_are_left_alone(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    ws.hook("stop", push=NO_PUSH)
    put(ws.store / "files" / "claude-memory" / "stray.md", "hand-made, not captured")      # not live, not pending
    put(mem / "b.md", "b")
    ws.hook("stop", push=NO_PUSH)
    names = g(ws.store, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert "files/claude-memory/stray.md" not in names


def test_item9_a_hand_edited_template_in_a_conflicted_entry_is_not_committed(ws, capsys):
    live = ws.cfg / "settings.json"
    put(live, json.dumps({"a": 1, "b": 1}))
    ws.hook("stop", push=NO_PUSH)
    base_commits = g(ws.store, "rev-list", "--count", "HEAD")
    put(ws.tpl(*SETTINGS), json.dumps({"a": 2, "b": 1}))              # a hand edit of the template ...
    put(live, json.dumps({"a": 1, "b": 2}))                           # ... and a live change: a conflict
    ws.hook("stop", push=NO_PUSH)
    assert "CONFLICT claude-settings" in capsys.readouterr().out
    assert g(ws.store, "rev-list", "--count", "HEAD") == base_commits
    assert "settings.json" in g(ws.store, "status", "--porcelain")    # left for the owner, uncommitted


def test_item9_a_guard_blocked_capture_is_retried_after_the_value_is_removed(ws, capsys):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "mail " + "someone" + AT + "example.org\n")      # the store guard blocks e-mail shapes
    ws.hook("stop", push=NO_PUSH)
    assert "guard blocked" in capsys.readouterr().out
    assert g(ws.store, "log", "-1", "--format=%s") == "init"
    put(mem / "a.md", "clean now\n")
    ws.hook("stop", push=NO_PUSH)
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD") == "files/claude-memory/a.md"
    assert g(ws.store, "show", "HEAD:files/claude-memory/a.md") == "clean now"


def test_item9_commit_paths_refuses_a_deny_listed_staged_path(ws):
    put(ws.store / "files" / "claude-memory" / "auth.json", '{"k": 1}')
    scan = es.make_scanner(ws.ctx(), "private", False)
    lines, done = es.commit_paths(ws.ctx(), "private", ws.store, ["files/claude-memory/auth.json"], "stop", scan)
    assert done is True and "deny-listed" in lines[0]
    assert g(ws.store, "log", "-1", "--format=%s") == "init"


def test_item9_commit_paths_reports_not_done_when_the_guard_blocks(ws):
    put(ws.store / "files" / "x" / "a.md", "mail " + "someone" + AT + "example.org")
    scan = es.make_scanner(ws.ctx(), "private", False)
    lines, done = es.commit_paths(ws.ctx(), "private", ws.store, ["files/x/a.md"], "stop", scan)
    assert done is False and "guard blocked" in lines[0]


# --- edge cases ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["", "0", "1"])
def test_edge_envsync_disable_present_with_any_value_disables(ws, capsys, value):
    put(ws.cfg / "settings.json", '{"a": 1}')
    env = dict(ws.env, ENVSYNC_DISABLE=value)
    assert ws.hook("stop", env=env) == 0
    assert capsys.readouterr().out == "" and not ws.tpl(*SETTINGS).exists() and not (ws.root / ".envsync").exists()


def test_edge_bootstrap_exits_non_zero_when_apply_reports_errors(ws, capsys):
    import bootstrap  # noqa: PLC0415
    put(ws.tpl(*SETTINGS), '{"a": ')                                # malformed rendered JSON
    assert bootstrap.main(["--root", str(ws.root), "--apply"], env=ws.env) == 1
    assert "not valid" in capsys.readouterr().out
