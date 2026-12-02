"""Live writes (validate, re-check, backup, retention) and path safety (design: Live writes, Path safety)."""
import json
import os

import pytest

from conftest import acts, es, make_link

SETTINGS = ("claude-settings", "settings.json")


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def seeded(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    return live


# --- live writes -------------------------------------------------------------------------------------
def test_invalid_rendered_json_is_refused_and_leaves_no_temp_file(ws):
    put(ws.tpl(*SETTINGS), '{"a": ')                                     # template pulled from another machine
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-settings", "")] == "error"                 # an entry-level error; the message names the member
    assert "settings.json" in es.format_results(res)[0] and "not valid" in es.format_results(res)[0]
    assert not (ws.cfg / "settings.json").exists() and not list(ws.cfg.glob("*.tmp"))


def test_invalid_rendered_toml_is_refused(ws):
    put(ws.tpl("codex-config", "config.toml"), "x = = 1\n")
    assert acts(es.reconcile_all(ws.ctx()))[("codex-config", "")] == "error"
    assert not (ws.codex / "config.toml").exists()


def test_a_cli_write_during_the_apply_is_never_overwritten(ws):
    live = seeded(ws)
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    calls = []

    def cli_writes(path):
        calls.append(path)
        path.write_text("written by the CLI", "utf-8")

    ctx = ws.ctx()
    ctx.after_tmp = cli_writes
    res = es.reconcile_all(ctx)
    assert calls and acts(res)[SETTINGS] == "conflict"                   # restarted, then both sides had changed
    assert live.read_text("utf-8") == "written by the CLI"
    assert not list(ws.cfg.glob("*.tmp")) and not (ws.root / ".envsync" / "backups").exists()
    assert (ws.root / ".envsync" / "conflicts" / "claude-settings" / "settings.json.live").exists()


def test_apply_restarts_when_the_cli_change_matches_the_decision(ws):
    live = seeded(ws)
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    ctx = ws.ctx()
    ctx.after_tmp = lambda path: put(path, '{"a": 2}')                   # the CLI happened to write the same bytes
    assert acts(es.reconcile_all(ctx))[SETTINGS] == "record"
    assert json.loads(live.read_text("utf-8")) == {"a": 2}


def test_backups_keep_the_newest_twenty_stamps(ws):
    base = ws.root / ".envsync" / "backups"
    for i in range(25):
        (base / f"2026010{i // 10}T0000{i % 10:02d}Z" / "e").mkdir(parents=True)
    es.prune_backups(ws.ctx())
    left = sorted(p.name for p in base.iterdir())
    assert len(left) == 20 and left[-1].startswith("20260102")           # the newest survive


def test_temp_file_replace_leaves_only_the_target(ws):
    live = seeded(ws)
    put(ws.tpl(*SETTINGS), '{"a": 9}')
    es.reconcile_all(ws.ctx())
    assert sorted(p.name for p in ws.cfg.iterdir() if p.is_file()) == ["settings.json"]
    assert json.loads(live.read_text("utf-8")) == {"a": 9}


# --- path safety -------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["a/../b", "a" + chr(92) + ".." + chr(92) + "b", "..", "x/.."])
def test_dotdot_is_refused_before_normalisation(raw):
    with pytest.raises(es.EntryError):
        es.refuse_dotdot(raw)


@pytest.mark.parametrize("raw", ["a/..b/c", "a/b..c", "...", "a/.hidden"])
def test_names_that_merely_contain_dots_are_fine(raw):
    es.refuse_dotdot(raw)


def test_entry_path_with_dotdot_is_an_entry_error(ws):
    manifest = (ws.root / "env" / "manifest.toml").read_text("utf-8").replace(
        "${CLAUDE_CONFIG_DIR}/settings.json", "${CLAUDE_CONFIG_DIR}/../elsewhere/settings.json")
    (ws.root / "env" / "manifest.toml").write_text(manifest, "utf-8")
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-settings", "")] == "error"
    assert "'..'" in es.format_results(res)[0]


def test_entry_must_start_with_a_variable_root(ws):
    manifest = (ws.root / "env" / "manifest.toml").read_text("utf-8").replace(
        "${CODEX_HOME}/config.toml", "relative/config.toml")
    (ws.root / "env" / "manifest.toml").write_text(manifest, "utf-8")
    assert acts(es.reconcile_all(ws.ctx()))[("codex-config", "")] == "error"


def test_symlink_or_junction_member_is_refused(ws, tmp_path):
    mem = ws.cfg / "projects" / "slug" / "memory"
    mem.mkdir(parents=True)
    target = tmp_path / "elsewhere"
    target.mkdir()
    make_link(mem / "evil.md", target)
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-memory", "")] == "error"
    assert "symlink" in es.format_results(res)[0]
    assert not (ws.store / "files" / "claude-memory").exists()


def test_member_under_a_symlink_or_junction_ancestor_is_refused(ws, tmp_path):
    real = tmp_path / "real-projects"
    (real / "slug" / "memory").mkdir(parents=True)
    put(real / "slug" / "memory" / "a.md", "a")
    ws.cfg.mkdir(exist_ok=True)
    make_link(ws.cfg / "projects", real)
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-memory", "")] == "error"
    assert not (ws.store / "files" / "claude-memory").exists()


def test_reparse_in_chain_reports_the_offending_component(ws, tmp_path):
    (tmp_path / "t").mkdir()
    make_link(tmp_path / "ln", tmp_path / "t")
    (tmp_path / "t" / "f").write_text("x")
    assert es.reparse_in_chain(tmp_path / "ln" / "f", tmp_path).name == "ln"
    assert es.reparse_in_chain(tmp_path / "t" / "f", tmp_path) is None


def test_overlapping_roots_are_refused(ws):
    for store in (ws.root / "inside", ws.root.parent, ws.root / ".envsync" / "x"):
        (ws.root / "local.toml").write_text(f"private_store = '{store}'\n", "utf-8")
        with pytest.raises(es.EnvError, match="overlap"):
            ws.ctx()
    (ws.root / "local.toml").write_text("private_store = 'relative/store'\n", "utf-8")
    with pytest.raises(es.EnvError, match="absolute"):
        ws.ctx()
    (ws.root / "local.toml").write_text("private_store = '/a/../b'\n", "utf-8")
    with pytest.raises(es.EnvError, match=r"\.\."):
        ws.ctx()


def test_a_store_inside_the_tree_is_allowed_only_as_an_ignored_clone(ws):
    store = ws.root / "store-clone"
    (store / ".git").mkdir(parents=True)
    (ws.root / "local.toml").write_text(f"private_store = '{store}'\n", "utf-8")
    with pytest.raises(es.EnvError, match="overlap"):  # not ignored by the public repository
        ws.ctx()
    (ws.root / ".gitignore").write_text("/store-clone/\n", "utf-8")
    ws.ctx()  # ignored clone: allowed
    (store / ".git").rmdir()
    with pytest.raises(es.EnvError, match="own clone"):  # ignored but not a clone (a cold destination has no dir at all)
        ws.ctx()


def test_an_unreadable_directory_is_an_error_never_a_set_of_deletions(ws, monkeypatch):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    es.reconcile_all(ws.ctx())
    real_scandir = os.scandir

    def deny(path):
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(str(mem)):
            raise PermissionError(13, "Permission denied")
        return real_scandir(path)

    before = (ws.root / ".envsync" / "state.json").read_text("utf-8")
    with monkeypatch.context() as m:
        m.setattr(es.os, "scandir", deny)
        res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-memory", "")] == "error"
    assert ws.tpl("claude-memory", "a.md").exists() and (mem / "a.md").exists()
    assert (ws.root / ".envsync" / "state.json").read_text("utf-8") == before


def test_a_missing_directory_after_the_first_sync_is_not_a_deletion(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    es.reconcile_all(ws.ctx())
    (mem / "a.md").unlink()
    mem.rmdir()
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("claude-memory", "")] == "error"
    assert ws.tpl("claude-memory", "a.md").exists()


# --- deny list ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["auth.json", "my-credentials.json", "Credentials.txt", "x.pem", "k.key",
                                  "api-token.txt", "a.sqlite", "a.sqlite3", "history.jsonl", "settings.local.json"])
def test_deny_list_matches(name):
    assert es.deny_listed(name)


@pytest.mark.parametrize("name", ["settings.json", "notes.md", "config.toml", "models.toml"])
def test_deny_list_leaves_ordinary_names_alone(name):
    assert not es.deny_listed(name)


def test_entry_whose_file_is_deny_listed_is_refused_whatever_the_manifest_says(ws):
    manifest = (ws.root / "env" / "manifest.toml").read_text("utf-8").replace(
        "${CODEX_HOME}/config.toml", "${CODEX_HOME}/auth.json")
    (ws.root / "env" / "manifest.toml").write_text(manifest, "utf-8")
    put(ws.codex / "auth.json", "{}")
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[("codex-config", "")] == "error"
    assert not (ws.store / "files" / "codex-config").exists()
