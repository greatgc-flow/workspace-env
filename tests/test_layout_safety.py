"""Reviewer inputs of the layout change, each refused at load or caught by the guard (design: Decision 10).

Every positive input is assembled from pieces so that this file itself passes the generic guard.
"""
import fnmatch
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import BS, GH_PRIVATE, MANIFEST, NO_PUSH, es, g, make_link, make_ws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bootstrap  # noqa: E402

PUB = '\n[[entry]]\nid = "{id}"\nstore = "public"\nlive = "{live}"\n'
NESTED = "workspace-env-private"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def nest_store(w):
    """Clone the private store inside the repository (ignored by it) and point local.toml at it."""
    nested = w.root / NESTED
    subprocess.run(["git", "clone", "-q", str(w.rem_store), str(nested)], check=True, capture_output=True)
    (w.root / ".gitignore").write_text(f"/.envsync/\n/local.toml\n/{NESTED}/\n", "utf-8")
    w.store = nested
    w.write_local()
    return nested


# --- A. public entries are explicit files; one template path, one entry ---------------------------------------
@pytest.mark.parametrize("entry", [
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}"\nkind = "dir"\n',
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}"\nkind = "dir"\ninclude = ["CLAUDE.md", "AGENTS.md"]\n',
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}/CLAUDE.md"\ninclude = ["*"]\n',
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}/.claude/skills/*/SKILL.md"\n',
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}/a?.md"\n',
    '\n[[entry]]\nid = "p"\nstore = "public"\nlive = "${WORKSPACE}/a[1].md"\n',
])
def test_a_public_entry_that_is_not_one_explicit_file_is_refused_at_load(tmp_path, entry):
    w = make_ws(tmp_path, MANIFEST + entry)
    with pytest.raises(es.EnvError, match="must name one file"):
        w.ctx()


def test_a_directory_entry_over_a_file_another_entry_publishes_cannot_be_built(tmp_path):
    """Reviewer input 6: a file entry for AGENTS.md ahead of a directory entry for AGENTS.md and CLAUDE.md."""
    entries = (PUB.format(id="a", live="${WORKSPACE}/AGENTS.md")
               + '\n[[entry]]\nid = "b"\nstore = "public"\nlive = "${WORKSPACE}"\nkind = "dir"\n'
                 'include = ["AGENTS.md", "CLAUDE.md"]\n')
    with pytest.raises(es.EnvError, match="must name one file"):
        make_ws(tmp_path, MANIFEST + entries).ctx()


@pytest.mark.parametrize("second", [
    "${WORKSPACE}/CLAUDE.md", "${WORKSPACE}" + BS + "CLAUDE.md", "${WORKSPACE}//CLAUDE.md", "${WORKSPACE}/claude.MD",
])
@pytest.mark.parametrize("store", ["public", "private"])
def test_a_live_path_listed_by_two_entries_is_refused_at_load(tmp_path, second, store):
    second_entry = f'\n[[entry]]\nid = "two"\nstore = "{store}"\nlive = {json.dumps(second)}\n'
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="one", live="${WORKSPACE}/CLAUDE.md") + second_entry)
    with pytest.raises(es.EnvError, match="two entries"):
        w.ctx()


def test_one_live_path_reached_by_two_spellings_of_a_variable_is_refused_at_load(tmp_path):
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="one", live="${WORKSPACE}/CLAUDE.md")
                + '\n[[entry]]\nid = "two"\nlive = "${CLAUDE_CONFIG_DIR}/CLAUDE.md"\n')
    with pytest.raises(es.EnvError, match="same live path"):
        es.load_ctx(w.root, dict(w.env, CLAUDE_CONFIG_DIR=str(w.workspace)), GH_PRIVATE)


def test_a_private_entry_reached_through_a_junction_onto_a_public_file_is_refused_at_load(tmp_path):
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="one", live="${WORKSPACE}/.claude/settings.json"))
    (w.workspace / ".claude").mkdir()
    alias = tmp_path / "alias"
    make_link(alias, w.workspace / ".claude")                  # CLAUDE_CONFIG_DIR is a junction to a published folder
    with pytest.raises(es.EnvError, match="same live path"):
        es.load_ctx(w.root, dict(w.env, CLAUDE_CONFIG_DIR=str(alias)), GH_PRIVATE)


def test_a_private_directory_entry_over_a_published_file_reports_an_error_and_writes_nothing(tmp_path):
    entries = (PUB.format(id="pub", live="${WORKSPACE}/.claude/settings.json")
               + '\n[[entry]]\nid = "mine"\nlive = "${WORKSPACE}/.claude"\nkind = "dir"\n')
    w = make_ws(tmp_path, MANIFEST + entries)
    put(w.workspace / ".claude" / "settings.json", "{}\n")
    res = {r.entry: r for r in es.reconcile_all(w.ctx())}
    assert res["mine"].action == "error" and "publishes" in res["mine"].detail
    assert not (w.store / "files" / "mine").exists()


@pytest.mark.parametrize("pattern", [
    "workspace/AGENTS.md", "workspace/*", "workspace/.claude/settings.json", "work*/AGENTS.md", "*/AGENTS.md", "workspace",
])
def test_public_auto_may_not_select_the_public_templates(tmp_path, pattern):
    """A protected template path in public_auto would let a hook commit it without its entry's checks."""
    manifest = MANIFEST.replace("public_auto = [", f"public_auto = [{json.dumps(pattern)}, ")
    w = make_ws(tmp_path, manifest)
    with pytest.raises(es.EnvError, match="public_auto pattern"):
        w.ctx()


@pytest.mark.skipif(not fnmatch.fnmatch("workspace", "WORKSPACE"), reason="file names are case-sensitive here")
@pytest.mark.parametrize("pattern", ["Workspace/*", "WORKSPACE/AGENTS.md", "WORK*/x.md", "Workspace"])
def test_the_public_auto_overlap_check_uses_the_case_rule_of_runtime_matching(tmp_path, pattern):
    """Reviewer input: on Windows match_public ignores case, so the load check must too."""
    assert es.match_public("workspace/AGENTS.md", ["Workspace/*"])         # the runtime rule being mirrored
    w = make_ws(tmp_path, MANIFEST.replace("public_auto = [", f"public_auto = [{json.dumps(pattern)}, "))
    with pytest.raises(es.EnvError, match="public_auto pattern"):
        w.ctx()


def test_a_manifest_guard_table_is_refused_the_guard_has_no_exemptions(tmp_path):
    w = make_ws(tmp_path, MANIFEST + '\n[guard]\nallow = ["x"]\n')
    with pytest.raises(es.EnvError, match="no exemptions"):
        w.ctx()


# --- A. a public entry never reaches this repository or the private store -------------------------------------
@pytest.mark.parametrize("live", [
    "${WORKSPACE}/workspace-env/x.md", "${WORKSPACE}/workspace-env/env/manifest.toml", "${WORKSPACE}/workspace-env/CLAUDE.md",
])
def test_a_public_entry_inside_the_repository_is_refused_at_load(tmp_path, live):
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="inside", live=live))
    with pytest.raises(es.EnvError, match="inside this repository"):
        w.ctx()


def test_a_public_entry_selecting_a_file_of_the_nested_private_store_is_refused_at_load(tmp_path):
    """Reviewer input 2: the entry, a matching template and a baseline all exist; load still refuses it."""
    live = f"${{WORKSPACE}}/workspace-env/{NESTED}/files/demo/notes.md"
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="leak", live=live))
    nested = nest_store(w)
    put(nested / "files" / "demo" / "notes.md", "private prose\n")
    put(w.root / "workspace" / "workspace-env" / NESTED / "files" / "demo" / "notes.md", "private prose\n")
    put(w.root / ".envsync" / "state.json", '{"entries": {"leak": {}}}')
    with pytest.raises(es.EnvError, match="inside this repository"):
        w.ctx()
    assert w.hook("stop", push=NO_PUSH) == 0                   # the hook refuses to run on a broken manifest: no commit
    assert g(w.root, "log", "-1", "--format=%s") == "init"


def test_a_public_entry_reached_through_a_junction_into_the_repository_is_refused_at_load(tmp_path):
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="lnk", live="${WORKSPACE}/shortcut/manifest.toml"))
    make_link(w.workspace / "shortcut", w.root / "env")
    with pytest.raises(es.EnvError, match="inside this repository"):
        w.ctx()


def test_a_public_entry_outside_the_workspace_variable_is_refused_at_load(tmp_path):
    w = make_ws(tmp_path, MANIFEST + PUB.format(id="elsewhere", live="${HOME}/x.md"))
    with pytest.raises(es.EnvError, match="WORKSPACE"):
        w.ctx()


# --- B. the guard has no exemptions: a path shape is always a finding -----------------------------------------
def scan(text):
    return es.scan_text(text, "t", "public")


@pytest.mark.parametrize("path", [
    "/c" + "/Users/" + ",sample/private-note.txt", "/c" + "/Users/", "/c" + "/Users", "/mnt/c" + "/Us" + "ers/me/x",
    "X:" + BS + "path with spaces" + BS + "private-note.txt", "X:" + "/path with spaces/private-note.txt",
    "/hom" + "e/alice", "/hom" + "e/alice/notes.txt", "/Us" + "ers/bob", "/Us" + "ers/bob/x/y.md",
    BS * 2 + "srv" + BS + "share", BS * 2 + "srv" + BS + "share" + BS + "dir" + BS + "f.txt",
    "Z:" + BS + "Other" + BS + "place", "Z:" + "/other/place",
    BS * 4 + "srv" + BS * 2 + "share", BS * 4 + "srv" + BS * 2 + "share" + BS * 2 + "dir" + BS * 2 + "f.txt",   # JSON-escaped
    "Z:" + BS * 2 + "Other" + BS * 2 + "place",
])
def test_every_path_shape_is_found_there_is_no_allow_list(path):
    assert [f.kind for f in scan("see " + path + " now")] == ["local-path"]


def test_a_json_escaped_unc_path_in_a_settings_file_is_found():
    """Reviewer input: in a JSON string every backslash is doubled, so every candidate start follows a backslash."""
    text = json.dumps({"hooks": {"cmd": BS * 2 + "srv" + BS + "share" + BS + "tool" + BS + "run.exe"}}, indent=1)
    assert BS * 4 + "srv" in text                                          # the escaped form really is what is scanned
    assert [f.kind for f in scan(text)] == ["local-path"]
    assert not scan(json.dumps({"pattern": "[" + BS * 2 + "/]", "text": "a " + BS * 2 + " b"}))


@pytest.mark.parametrize("text", ["https://example.org/home/page", "a/home/b", "set [\\\\/] as a class", "/home/<name>/",
                                  "/Us" + "ers/<name>/", "the " + BS * 2 + " escape", "a drive letter plus a separator"])
def test_path_lookalikes_and_words_are_not_flagged(text):
    assert not scan(text)


# --- C. [private] values are single lines ---------------------------------------------------------------------
@pytest.mark.parametrize("assign", [
    'NOTE = "first\\r\\nsecond"', "NOTE = '''first\nsecond'''", 'NOTE = "first\\nsecond"', 'NOTE = "first\\rsecond"',
])
def test_a_multi_line_private_value_is_refused_at_load_naming_the_key_only(ws, assign):
    path = ws.root / "local.toml"
    path.write_bytes(path.read_bytes() + (assign + "\n").encode())             # appended to the [private] table
    with pytest.raises(es.EnvError) as exc:
        ws.ctx()
    assert "NOTE" in str(exc.value) and "single line" in str(exc.value)
    assert "first" not in str(exc.value) and "second" not in str(exc.value)


def test_a_multi_line_private_value_in_an_include_is_refused_too(ws):
    put(ws.base / "inc.toml", "[private]\nNOTE = '''a\nb'''\n")
    path = ws.root / "local.toml"
    path.write_text(f"include = ['{(ws.base / 'inc.toml').as_posix()}']\n" + path.read_text("utf-8"), "utf-8")
    with pytest.raises(es.EnvError, match="NOTE must be a single line"):
        ws.ctx()


def test_a_single_line_private_value_and_a_multi_line_plain_variable_still_load(ws):
    path = ws.root / "local.toml"
    path.write_text(path.read_text("utf-8").replace("[vars]\n", "[vars]\nBLOCK = '''a\nb'''\n"), "utf-8")
    assert "BLOCK" in ws.ctx().vars


# --- D. the private store destination itself must be ignored ---------------------------------------------------
def cold(tmp_path, ignore):
    w = make_ws(tmp_path, MANIFEST)
    put(w.store / "vars.toml", '[vars]\nCLAUDE_PROJECT_SLUG = "slug"\n')
    g(w.store, "add", "-A")
    g(w.store, "commit", "-q", "-m", "vars")
    g(w.store, "push", "-q", "origin", "main")
    nested = w.root / NESTED
    (w.root / ".gitignore").write_text("/.envsync/\n/local.toml\n" + ignore, "utf-8")
    (w.root / "local.toml").write_text(f"include = ['{nested.as_posix()}/vars.toml']\n"
                                       f"private_store = '{nested.as_posix()}'\nprivate_remote = '{w.rem_store}'\n", "utf-8")
    return w, nested


def test_a_cold_bootstrap_clones_the_nested_store_before_its_includes(tmp_path, monkeypatch, capsys):
    w, nested = cold(tmp_path, f"/{NESTED}/\n")
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    bootstrap.main(["--root", str(w.root)], env=w.env)                       # dry run
    assert "private store: would clone" in capsys.readouterr().out and not nested.exists()
    assert bootstrap.main(["--root", str(w.root), "--apply"], env=w.env) == 0
    assert (nested / ".git").is_dir() and (nested / "vars.toml").exists()
    assert (nested / ".git" / "hooks" / "pre-push").exists() and (w.root / ".git" / "hooks" / "pre-push").exists()
    assert w.ctx().vars["CLAUDE_PROJECT_SLUG"] == "slug"                     # the include is read strictly afterwards
    assert not g(w.root, "status", "--porcelain").count(NESTED)              # ignored by the repository


@pytest.mark.parametrize("ignore", ["", f"/{NESTED}/x\n", f"/{NESTED}/vars.toml\n"])
def test_a_cold_destination_that_is_not_itself_ignored_is_refused_before_cloning(tmp_path, capsys, ignore):
    """Reviewer input 7: a rule for a child path only is not an ignore rule for the store."""
    w, nested = cold(tmp_path, ignore)
    assert bootstrap.main(["--root", str(w.root), "--apply"], env=w.env) == 2
    assert "roots overlap" in capsys.readouterr().err and not nested.exists()


def test_an_existing_nested_clone_with_only_a_child_rule_is_refused_at_load(tmp_path):
    w = make_ws(tmp_path, MANIFEST)
    nest_store(w)
    (w.root / ".gitignore").write_text(f"/.envsync/\n/local.toml\n/{NESTED}/x\n", "utf-8")
    with pytest.raises(es.EnvError, match="roots overlap"):
        w.ctx()


# --- E. the workspace root is a plain folder: inside any git checkout, every command refuses --------------------
@pytest.fixture(params=["file", "dir", "parent-dir", "parent-file"])
def marked(request, tmp_path, monkeypatch):
    """A git checkout at the workspace root itself or at an ancestor of it (an outer checkout)."""
    entry = '\n[[entry]]\nid = "claude-local-md"\nlive = "${WORKSPACE}/CLAUDE.local.md"\n'
    w = make_ws(tmp_path, MANIFEST + entry)
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    put(w.store / "files" / "claude-local-md" / "CLAUDE.local.md", "private rules\n")
    g(w.store, "add", "-A")
    g(w.store, "commit", "-q", "-m", "local md")
    g(w.store, "push", "-q", "origin", "main")
    where = w.workspace if request.param in ("file", "dir") else w.base         # the root itself, or its parent folder
    if request.param.endswith("file"):
        (where / ".git").write_text("gitdir: elsewhere\n", "utf-8")            # a linked worktree
    else:
        (where / ".git").mkdir()                                                # an outer checkout
    return w


def test_a_workspace_root_inside_a_git_checkout_fails_the_load(marked):
    with pytest.raises(es.EnvError, match="inside a git checkout"):
        marked.ctx()


def test_a_workspace_root_inside_a_git_checkout_is_not_a_lead_session_and_a_hook_does_nothing(marked):
    assert not es.is_lead_session({"cwd": str(marked.workspace)}, marked.env, marked.root)
    put(marked.workspace / "CLAUDE.md", "# rules\n")
    assert marked.hook("stop", push=NO_PUSH) == 0
    assert g(marked.root, "log", "-1", "--format=%s") == "init" and not (marked.root / ".envsync" / "state.json").exists()


@pytest.mark.parametrize("apply", [False, True])
def test_bootstrap_inside_a_git_checkout_refuses_and_restores_nothing(marked, capsys, apply):
    """Reviewer input: an outer checkout (at the root or above it) must not receive the private CLAUDE.local.md."""
    args = ["--root", str(marked.root)] + (["--apply"] if apply else [])
    assert bootstrap.main(args, env=marked.env) == 2
    assert "inside a git checkout" in capsys.readouterr().err and not (marked.workspace / "CLAUDE.local.md").exists()


def test_the_apply_command_inside_a_git_checkout_refuses(marked, capsys):
    assert es.main(["--root", str(marked.root), "apply"], env=marked.env) == 2
    assert "inside a git checkout" in capsys.readouterr().err and not (marked.workspace / "CLAUDE.local.md").exists()
