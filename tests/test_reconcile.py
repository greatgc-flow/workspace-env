"""The reconciliation table, first sync, deletions, changed variables, conflicts, directions (design: Sync state)."""
import json

import pytest

from conftest import BS, WIN, WIN2, acts, es

SETTINGS = ("claude-settings", "settings.json")


@pytest.mark.parametrize("repo,live,base,want", [
    ("a", "a", {"repo": "a", "live": "a"}, "none"),
    ("a", "b", {"repo": "a", "live": "a"}, "capture"),
    ("b", "a", {"repo": "a", "live": "a"}, "apply"),
    ("b", "b", {"repo": "a", "live": "a"}, "record"),
    ("b", "c", {"repo": "a", "live": "a"}, "conflict"),
    (None, "a", {"repo": "a", "live": "a"}, "apply"),        # template deleted, live unchanged: delete live
    ("a", None, {"repo": "a", "live": "a"}, "capture"),      # live deleted, template unchanged: delete template
    (None, None, {"repo": "a", "live": "a"}, "record"),
    ("a", "a", None, "record"),                              # no state, equal after render
    ("a", "b", None, "conflict"),                            # no state, both exist, differ
    ("a", None, None, "apply"),                              # no state, template only: copy to live
    (None, "a", None, "capture"),                            # no state, live only: copy to the store
    (None, None, None, "none"),
])
def test_decision_table(repo, live, base, want):
    assert es.decide(repo, live, base) == want


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def test_first_sync_live_only_captures_with_placeholders(ws):
    live = ws.cfg / "settings.json"
    put(live, json.dumps({"dir": str(ws.cfg), "n": 1}))
    res = es.reconcile_all(ws.ctx())
    assert acts(res)[SETTINGS] == "capture"
    tpl = ws.tpl(*SETTINGS).read_text("utf-8")
    assert "${CLAUDE_CONFIG_DIR" in tpl and str(ws.cfg) not in tpl
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "none"          # baseline recorded: nothing more to do


def test_new_machine_restores_byte_identical_including_crlf(ws):
    live = ws.cfg / "settings.json"
    original = ('{"a": 1,\r\n "dir": ' + json.dumps(str(ws.cfg)) + '}\r\n').encode("utf-8")
    live.write_bytes(original)
    es.reconcile_all(ws.ctx())
    live.unlink()
    (ws.root / ".envsync" / "state.json").unlink()                       # a machine with no history
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "apply"
    assert live.read_bytes() == original


def test_live_change_captures_and_template_change_applies_with_exact_backup(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    put(live, '{"a": 2}')
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "capture"
    assert json.loads(ws.tpl(*SETTINGS).read_text("utf-8")) == {"a": 2}
    old = b'{"a": 2}'
    put(ws.tpl(*SETTINGS), '{"a": 3}')                                   # another machine changed the template
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "apply"
    assert json.loads(live.read_text("utf-8")) == {"a": 3}
    backups = list((ws.root / ".envsync" / "backups").glob("*/claude-settings/settings.json"))
    assert len(backups) == 1 and backups[0].read_bytes() == old


def test_both_changed_to_the_same_rendering_only_records(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    put(live, '{"a": 5}')
    put(ws.tpl(*SETTINGS), '{"a": 5}')
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "record"
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "none"


def test_conflict_keeps_both_versions_stops_the_entry_and_continues_elsewhere(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a1")
    put(mem / "b.md", "b1")
    put(ws.codex / "config.toml", "x = 1\n")
    es.reconcile_all(ws.ctx())
    put(mem / "a.md", "a-live")
    put(ws.tpl("claude-memory", "a.md"), "a-repo")
    put(mem / "b.md", "b-live")                                          # would be captured on its own
    put(ws.codex / "config.toml", "x = 2\n")
    ctx = ws.ctx()
    res = es.reconcile_all(ctx)
    a = acts(res)
    assert a[("claude-memory", "a.md")] == "conflict" and a[("claude-memory", "b.md")] == "none"
    assert a[("codex-config", "config.toml")] == "capture"               # other entries keep reconciling
    assert ws.tpl("claude-memory", "b.md").read_text("utf-8") == "b1"    # the conflicting entry was not touched
    assert (mem / "a.md").read_text("utf-8") == "a-live"
    assert ws.tpl("claude-memory", "a.md").read_text("utf-8") == "a-repo"
    cdir = ws.root / ".envsync" / "conflicts" / "claude-memory"
    assert (cdir / "a.md.repo").read_text("utf-8") == "a-repo" and (cdir / "a.md.live").read_text("utf-8") == "a-live"
    line = es.format_results(res)[0]
    assert "CONFLICT claude-memory" in line and "capture --force claude-memory" in line \
        and "apply --force claude-memory" in line and str(cdir) in line
    assert not list((ws.root / ".envsync").glob("backups/*/claude-memory/*"))   # nothing was replaced


def test_force_resolves_a_conflict_in_the_chosen_direction(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    put(live, '{"a": "live"}')
    put(ws.tpl(*SETTINGS), '{"a": "repo"}')
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "conflict"
    es.reconcile_all(ws.ctx(), "capture", ["claude-settings"], force="capture")
    assert json.loads(ws.tpl(*SETTINGS).read_text("utf-8")) == {"a": "live"}
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "none"
    put(live, '{"a": "live2"}')
    put(ws.tpl(*SETTINGS), '{"a": "repo2"}')
    es.reconcile_all(ws.ctx(), "apply", ["claude-settings"], force="apply")
    assert json.loads(live.read_text("utf-8")) == {"a": "repo2"}


def test_deletions_propagate_with_a_backup_of_the_live_file(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    put(mem / "a.md", "a")
    put(mem / "b.md", "b")
    es.reconcile_all(ws.ctx())
    (mem / "a.md").unlink()                                              # live deletion, template unchanged
    ws.tpl("claude-memory", "b.md").unlink()                             # template deletion, live unchanged
    a = acts(es.reconcile_all(ws.ctx()))
    assert a[("claude-memory", "a.md")] == "capture" and a[("claude-memory", "b.md")] == "apply"
    assert not ws.tpl("claude-memory", "a.md").exists() and not (mem / "b.md").exists()
    saved = list((ws.root / ".envsync" / "backups").glob("*/claude-memory/b.md"))
    assert len(saved) == 1 and saved[0].read_bytes() == b"b"
    assert acts(es.reconcile_all(ws.ctx())).get(("claude-memory", "a.md"), "none") == "none"


def test_a_changed_variable_value_is_applied_not_kept(ws):
    ws.write_local(vars={"WINROOT": WIN})
    live = ws.cfg / "settings.json"
    put(live, json.dumps({"p": WIN + BS + "x"}))
    es.reconcile_all(ws.ctx())
    assert "${WINROOT:esc}" in ws.tpl(*SETTINGS).read_text("utf-8")
    ws.write_local(vars={"WINROOT": WIN2})                               # the project moved
    assert acts(es.reconcile_all(ws.ctx()))[SETTINGS] == "apply"
    assert json.loads(live.read_text("utf-8")) == {"p": WIN2 + BS + "x"}


def test_direction_limited_runs_report_the_other_direction_and_touch_nothing(ws):
    live = ws.cfg / "settings.json"
    put(live, '{"a": 1}')
    es.reconcile_all(ws.ctx())
    put(ws.tpl(*SETTINGS), '{"a": 2}')
    res = es.reconcile_all(ws.ctx(), "capture")
    assert acts(res)[SETTINGS] == "needs-apply" and json.loads(live.read_text("utf-8")) == {"a": 1}
    assert "envsync apply claude-settings" in es.format_results(res)[0]
    es.reconcile_all(ws.ctx(), "apply")
    put(live, '{"a": 3}')
    res = es.reconcile_all(ws.ctx(), "apply")
    assert acts(res)[SETTINGS] == "needs-capture" and json.loads(ws.tpl(*SETTINGS).read_text("utf-8")) == {"a": 2}


def test_dry_run_and_status_write_nothing(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    assert es.main(["--root", str(ws.root), "status"], env=ws.env) == 0
    assert "would capture claude-settings" in capsys.readouterr().out
    assert not ws.tpl(*SETTINGS).exists() and not (ws.root / ".envsync" / "state.json").exists()
    assert es.main(["--root", str(ws.root), "capture", "--dry-run"], env=ws.env) == 0
    assert not ws.tpl(*SETTINGS).exists()


def test_directory_entry_filters_by_include_and_deny_list(ws):
    mem = ws.cfg / "projects" / "slug" / "memory"
    for name in ("a.md", "token-notes.md", "notes.txt", "my-credentials.md"):
        put(mem / name, name)
    es.reconcile_all(ws.ctx())
    kept = sorted(p.name for p in (ws.store / "files" / "claude-memory").iterdir())
    assert kept == ["a.md"]                                              # *.md only, never the deny-listed names


def test_cli_exit_codes_and_unknown_entry(ws, capsys):
    put(ws.cfg / "settings.json", '{"a": 1}')
    assert es.main(["--root", str(ws.root), "sync"], env=ws.env) == 0
    put(ws.cfg / "settings.json", '{"a": 2}')
    put(ws.tpl(*SETTINGS), '{"a": 3}')
    assert es.main(["--root", str(ws.root), "sync"], env=ws.env) == 1       # conflict
    assert es.main(["--root", str(ws.root), "capture", "nope"], env=ws.env) == 2
    assert es.main(["--root", str(ws.root / "missing"), "status"], env=ws.env) == 2
    with pytest.raises(SystemExit) as e:
        es.main(["bogus"], env=ws.env)
    assert e.value.code == 2


def test_no_private_store_skips_entries_with_one_notice(ws, capsys):
    ws.write_local(store=False)
    put(ws.cfg / "settings.json", '{"a": 1}')
    assert es.main(["--root", str(ws.root), "sync"], env=ws.env) == 0
    out = capsys.readouterr().out
    assert out.count("no private store") == 1
