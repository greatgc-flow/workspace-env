"""Hooks and the git cycle: lead gate, stdin filter, fast-forward, conflicts, isolated index, push rules, lock."""
import json

import pytest

from conftest import GH_PRIVATE, GH_PUBLIC, NO_PUSH, PRIVATE_NAME, es, g

AT = "@"
SETTINGS = ("claude-settings", "settings.json")


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def last_push(ws):
    return json.loads((ws.root / ".envsync" / "last_push.json").read_text("utf-8"))


def remote_commit(other, path, text, msg="remote change"):
    put(other / path, text)
    g(other, "add", "-A")
    g(other, "commit", "-q", "-m", msg)
    g(other, "push", "-q")


# --- lead gate and stdin filter ----------------------------------------------------------------------
def lead(ws, cwd, env=None):
    return es.is_lead_session({"cwd": str(cwd)}, env or ws.env, ws.root)


@pytest.mark.parametrize("how", ["elsewhere", "entrypoint", "disabled", "worktree", "repo-folder", "subfolder"])
def test_a_non_lead_session_exits_before_any_git_or_file_operation(ws, monkeypatch, capsys, tmp_path, how):
    put(ws.cfg / "settings.json", '{"a": 1}')
    calls = []
    monkeypatch.setattr(es, "git", lambda *a, **k: calls.append(a))
    env, root, cwd = dict(ws.env), ws.root, ws.workspace
    if how == "elsewhere":
        cwd = tmp_path
    elif how == "entrypoint":
        env["CLAUDE_CODE_ENTRYPOINT"] = "sdk-cli"           # a headless `claude -p` peer
    elif how == "disabled":
        env["ENVSYNC_DISABLE"] = "1"
    elif how == "repo-folder":
        cwd = ws.root                                       # inside the repository, not at the workspace root
    elif how == "subfolder":
        cwd = ws.workspace / "peerhub"
        cwd.mkdir()
    else:
        root = ws.workspace / "linked-worktree"             # a linked worktree has a .git file, not a directory
        (root / "env").mkdir(parents=True)
        (root / "env" / "manifest.toml").write_text((ws.root / "env" / "manifest.toml").read_text("utf-8"), "utf-8")
        (root / ".git").write_text("gitdir: elsewhere\n", "utf-8")
    rc = es.main(["--root", str(root), "hook", "stop"], env=env, stdin=json.dumps({"cwd": str(cwd)}),
                 run_gh=GH_PRIVATE, push=es.push_repo)
    assert rc == 0 and calls == [] and capsys.readouterr().out == ""
    assert not (root / ".envsync").exists() and not ws.tpl(*SETTINGS).exists()


def test_the_lead_gate_is_true_only_at_the_workspace_root(ws, tmp_path):
    assert lead(ws, ws.workspace)
    assert lead(ws, str(ws.workspace) + "/")                              # spelling does not matter
    assert not lead(ws, ws.root) and not lead(ws, ws.workspace / "sub") and not lead(ws, tmp_path)
    assert not lead(ws, ws.workspace, dict(ws.env, CLAUDE_CODE_ENTRYPOINT="sdk-cli"))
    assert not lead(ws, ws.workspace, dict(ws.env, ENVSYNC_DISABLE="1"))


def test_a_missing_cwd_or_garbage_stdin_is_not_a_lead_signal(ws, capsys):
    for text in ("", "not json", "[]", json.dumps({})):
        assert es.main(["--root", str(ws.root), "hook", "stop"], env=ws.env, stdin=text) == 0
    assert capsys.readouterr().out == "" and not (ws.root / ".envsync").exists()


def test_post_tool_use_miss_exits_without_git(ws, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(es, "git", lambda *a, **k: calls.append(a))
    for target in (ws.root / "unrelated.txt", ws.cfg / "projects" / "slug" / "memory" / "token-notes.md",
                   "relative/../escape.md", None):
        assert ws.hook("post-tool-use", file_path=target) == 0
    assert calls == [] and capsys.readouterr().out == ""


def test_post_tool_use_hit_runs_the_cycle_for_that_entry_only(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    put(ws.codex / "config.toml", "x = 1\n")
    ws.hook("post-tool-use", file_path=ws.cfg / "settings.json")
    assert not ws.tpl("codex-config", "config.toml").exists()          # other entries wait for Stop
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD") == "files/claude-settings/settings.json"
    assert g(ws.root, "log", "-1", "--format=%s") == "init"             # the public repository was not touched


def test_post_tool_use_on_a_directory_member(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    ws.hook("post-tool-use", file_path=mem / "a.md")
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD") == "files/claude-memory/a.md"


def test_hooks_report_and_return_zero_on_any_failure(ws, capsys):
    (ws.root / "env" / "manifest.toml").write_text('schema = 2\nworkspace = ".."\n', "utf-8")
    assert ws.hook("stop") == 0
    assert "hook error" in capsys.readouterr().out


# --- the cycle ---------------------------------------------------------------------------------------
def test_stop_captures_commits_and_pushes(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    assert ws.hook("stop") == 0
    out = capsys.readouterr().out
    assert "captured claude-settings" in out and "committed private" in out
    assert g(ws.store, "log", "-1", "--format=%s") == "envsync: stop claude-settings"
    assert "Envsync-Auto: 1" in g(ws.store, "log", "-1", "--format=%B").splitlines()
    assert g(ws.store, "rev-parse", "HEAD") == g(ws.rem_store, "rev-parse", "main")
    assert last_push(ws)["private"]["ok"] is True


def test_a_clean_session_start_prints_nothing(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop")
    capsys.readouterr()
    assert ws.hook("session-start") == 0 and capsys.readouterr().out == ""


def test_session_start_fast_forwards_and_applies_a_remote_template_change(ws, capsys):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    ws.hook("stop")
    capsys.readouterr()
    other = ws.clone_store()
    remote_commit(other, "files/claude-settings/settings.json", '{"a": 2}')
    assert ws.hook("session-start") == 0
    assert "applied claude-settings" in capsys.readouterr().out
    assert json.loads(live.read_text("utf-8")) == {"a": 2}
    assert g(ws.store, "rev-parse", "HEAD") == g(other, "rev-parse", "HEAD")


def test_stop_before_session_start_reports_a_conflict_and_pushes_nothing(ws, capsys):
    """The review's negative test: remote and live change different keys of one member from a common baseline."""
    live = ws.cfg / "settings.json"
    put(live, json.dumps({"a": 1, "b": 1}))
    ws.hook("stop")                                                       # common baseline, pushed
    capsys.readouterr()
    other = ws.clone_store()
    remote_commit(other, "files/claude-settings/settings.json", json.dumps({"a": 2, "b": 1}))
    tip = g(ws.rem_store, "rev-parse", "main")
    put(live, json.dumps({"a": 1, "b": 2}))                               # a CLI changed the other key
    assert ws.hook("stop") == 0                                           # Stop runs before SessionStart
    assert "CONFLICT claude-settings" in capsys.readouterr().out
    cdir = ws.root / ".envsync" / "conflicts" / "claude-settings"
    assert json.loads((cdir / "settings.json.repo").read_text("utf-8")) == {"a": 2, "b": 1}
    assert json.loads((cdir / "settings.json.live").read_text("utf-8")) == {"a": 1, "b": 2}
    assert g(ws.rem_store, "rev-parse", "main") == tip                    # nothing pushed
    assert g(ws.store, "rev-parse", "HEAD") == tip                        # fast-forwarded, no commit of ours
    assert json.loads(live.read_text("utf-8")) == {"a": 1, "b": 2}        # neither side was overwritten
    assert json.loads(ws.tpl(*SETTINGS).read_text("utf-8")) == {"a": 2, "b": 1}
    assert ws.hook("session-start") == 0 and "CONFLICT claude-settings" in capsys.readouterr().out
    assert json.loads(live.read_text("utf-8")) == {"a": 1, "b": 2}


def test_a_diverged_repository_stops_and_reports(ws, capsys):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    ws.hook("stop")
    capsys.readouterr()
    put(ws.store / "README.md", "local edit\n")
    g(ws.store, "add", "-A")
    g(ws.store, "commit", "-q", "-m", "local hand edit")                  # unpushed
    remote_commit(ws.clone_store(), "README.md", "remote edit\n")          # remote advanced too
    put(live, '{"a": 5}')
    assert ws.hook("session-start") == 0
    out = capsys.readouterr().out
    assert "both advanced" in out and "private" in out
    assert json.loads(ws.tpl(*SETTINGS).read_text("utf-8")) == {"a": 1}   # nothing was reconciled


def test_offline_cycle_still_captures_and_commits_locally(ws):
    g(ws.store, "remote", "set-url", "origin", str(ws.base / "nowhere.git"))
    put(ws.cfg / "settings.json", '{"a": 1}')
    assert ws.hook("stop") == 0
    assert g(ws.store, "log", "-1", "--format=%s") == "envsync: stop claude-settings"


def test_the_isolated_index_leaves_hand_staged_changes_alone(ws):
    put(ws.store / "README.md", "hand edit\n")
    g(ws.store, "add", "README.md")                                       # staged by hand
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD").splitlines() == ["files/claude-settings/settings.json"]
    assert g(ws.store, "diff", "--cached", "--name-only").splitlines() == ["README.md"]
    assert g(ws.store, "status", "--porcelain") == "M  README.md"         # the hook's file is in step, not "deleted"
    g(ws.store, "commit", "-q", "-m", "hand commit")                      # a following hand commit
    assert "files/claude-settings/settings.json" in g(ws.store, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
    assert g(ws.store, "show", "--name-only", "--format=", "HEAD").splitlines() == ["README.md"]
    assert g(ws.store, "show", "HEAD:README.md") == "hand edit"


def test_an_outgoing_hand_commit_stops_the_automatic_push(ws, capsys):
    tip = g(ws.rem_store, "rev-parse", "main")
    put(ws.store / "README.md", "hand\n")
    g(ws.store, "add", "-A")
    g(ws.store, "commit", "-q", "-m", "hand commit")                      # outgoing, not an envsync commit
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop")
    assert g(ws.rem_store, "rev-parse", "main") == tip
    rec = last_push(ws)["private"]
    assert rec["ok"] is False and "hand commit" in rec["message"]
    capsys.readouterr()
    ws.hook("session-start")
    assert "last private push failed" in capsys.readouterr().out


def test_a_rejected_push_is_recorded_and_reported(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    remote_commit(ws.clone_store(), "README.md", "someone else\n")        # the remote moved after our fetch
    ok, msg = es.push_repo(ws.ctx(), "private")
    assert ok is False and last_push(ws)["private"]["ok"] is False
    capsys.readouterr()
    ws.hook("session-start")                                              # fetch finds a diverged store
    assert "envsync:" in capsys.readouterr().out


# --- private store remote check ----------------------------------------------------------------------
def test_the_private_remote_is_checked_before_every_push(ws):
    calls = []

    def gh(args):
        calls.append(args)
        return GH_PRIVATE(args)

    for n in (1, 2):
        put(ws.cfg / "settings.json", f'{{"a": {n}}}')
        assert ws.hook("stop", run_gh=gh) == 0
    assert len(calls) == 2 and calls[0][:2] == ["repo", "view"] and "visibility" in calls[0]
    assert g(ws.store, "rev-parse", "HEAD") == g(ws.rem_store, "rev-parse", "main")


@pytest.mark.parametrize("gh", [GH_PUBLIC, lambda a: (1, ""), lambda a: (0, "not json"), lambda a: (0, "{}")],
                         ids=["public", "gh-fails", "bad-json", "no-visibility"])
def test_nothing_is_pushed_unless_visibility_is_private(ws, gh):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", run_gh=gh)
    assert g(ws.rem_store, "rev-parse", "main") != g(ws.store, "rev-parse", "HEAD")
    rec = last_push(ws)["private"]
    assert rec["ok"] is False and "PRIVATE" in rec["message"]


def test_nothing_is_pushed_when_the_url_differs_from_private_remote(ws):
    text = (ws.root / "local.toml").read_text("utf-8").replace(str(ws.rem_store), "https://example.org/other.git")
    (ws.root / "local.toml").write_text(text, "utf-8")
    calls = []
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", run_gh=lambda a: calls.append(a) or GH_PRIVATE(a))
    assert calls == [] and "differs" in last_push(ws)["private"]["message"]


def test_the_store_may_not_push_to_the_public_remote(ws):
    put(ws.cfg / "settings.json", '{"a": 1}')
    ws.hook("stop", push=NO_PUSH)
    g(ws.store, "remote", "set-url", "origin", str(ws.rem_pub))
    text = (ws.root / "local.toml").read_text("utf-8").replace(str(ws.rem_store), str(ws.rem_pub))
    (ws.root / "local.toml").write_text(text, "utf-8")
    calls = []
    ok, msg = es.push_repo(ws.ctx(run_gh=lambda a: calls.append(a) or GH_PRIVATE(a)), "private")
    assert ok is False and "public remote" in msg and calls == []


# --- public_auto -------------------------------------------------------------------------------------
def test_public_auto_commits_only_listed_paths_through_the_isolated_index(ws):
    put(ws.root / "CLAUDE.md", "# rules\nmore\n")
    put(ws.root / "notes.txt", "hand file\n")
    g(ws.root, "add", "notes.txt")                                        # staged by hand, not public_auto
    put(ws.root / "scratch.py", "x = 1\n")                                # not listed
    put(ws.root / ".claude" / "hooks" / "h.py", "print(1)\n")
    put(ws.root / ".claude" / "hooks" / "sub" / "deep.py", "x = 1\n")     # two levels: not a one-level glob
    put(ws.root / ".claude" / "skills" / "s" / "SKILL.md", "# skill\n")
    ws.hook("stop")
    names = set(g(ws.root, "show", "--name-only", "--format=", "HEAD").splitlines())
    assert names == {"CLAUDE.md", ".claude/hooks/h.py", ".claude/skills/s/SKILL.md"}
    assert g(ws.root, "diff", "--cached", "--name-only").splitlines() == ["notes.txt"]
    assert g(ws.root, "rev-parse", "HEAD") == g(ws.rem_pub, "rev-parse", "main")


def test_post_tool_use_on_a_public_file_commits_only_that_file(ws):
    put(ws.root / "CLAUDE.md", "# rules\nmore\n")
    put(ws.root / "AGENTS.md", "# agents\nmore\n")
    ws.hook("post-tool-use", file_path=ws.root / "CLAUDE.md", push=NO_PUSH)
    assert g(ws.root, "show", "--name-only", "--format=", "HEAD") == "CLAUDE.md"
    assert "AGENTS.md" in g(ws.root, "status", "--porcelain")


def test_the_guard_blocks_a_leaking_public_commit(ws, capsys):
    put(ws.root / "CLAUDE.md", "uses " + PRIVATE_NAME + "\n")
    ws.hook("stop")
    out = capsys.readouterr().out
    assert "guard blocked" in out and "private value PROJ_A" in out and PRIVATE_NAME not in out
    assert g(ws.root, "log", "-1", "--format=%s") == "init"


def test_the_commit_is_refused_when_the_identity_is_not_noreply(ws, monkeypatch, capsys):
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "real" + AT + "example.org")
    put(ws.root / "CLAUDE.md", "# rules\nmore\n")
    ws.hook("stop")
    assert "not a noreply address" in capsys.readouterr().out
    assert g(ws.root, "log", "-1", "--format=%s") == "init"


# --- lock --------------------------------------------------------------------------------------------
def test_the_lock_excludes_a_second_holder_and_is_released(tmp_path):
    p = tmp_path / "lock"
    with es.file_lock(p, 0) as first:
        with es.file_lock(p, 0) as second:
            assert first and not second
    with es.file_lock(p, 0) as again:
        assert again


def test_a_locked_cycle_is_skipped_quietly_by_post_tool_use_and_reported_by_stop(ws, monkeypatch):
    monkeypatch.setattr(es, "LOCK_WAIT", 0)
    put(ws.cfg / "settings.json", '{"a": 1}')
    with es.file_lock(ws.root / ".envsync" / "lock", 0) as held:
        assert held
        assert es.run_cycle(ws.ctx(), "post-tool-use", "capture", es.Scope(), NO_PUSH) == []
        assert "holds the lock" in es.run_cycle(ws.ctx(), "stop", "capture", es.Scope(), NO_PUSH)[0]
    assert not ws.tpl(*SETTINGS).exists()
    assert es.run_cycle(ws.ctx(), "stop", "capture", es.Scope(), NO_PUSH)           # the next Stop catches up
    assert ws.tpl(*SETTINGS).exists()
