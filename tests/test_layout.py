"""The workspace layout: the repository is a clone inside a plain workspace folder, and the rule files the AI CLIs
read at the workspace root are public entries (one explicit file each) whose templates live in the repository under
`workspace/`."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import BS, MANIFEST, NO_PUSH, PRIVATE_NAME, es, g, make_ws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bootstrap  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SKILL = ".claude/skills/s/SKILL.md"
HOOK = ".claude/hooks/h.py"
FILES = ["CLAUDE.md", "AGENTS.md", ".claude/settings.json", HOOK, SKILL]
IDS = {"CLAUDE.md": "rules-claude-md", "AGENTS.md": "rules-agents-md", ".claude/settings.json": "rules-settings",
       HOOK: "rules-hook", SKILL: "skill-s"}
PUBLIC_ENTRIES = "".join(f'\n[[entry]]\nid = "{IDS[f]}"\nstore = "public"\nlive = "${{WORKSPACE}}/{f}"\n' for f in FILES)


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture
def pws(tmp_path, monkeypatch):
    w = make_ws(tmp_path, MANIFEST + PUBLIC_ENTRIES)
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    return w


def head_files(repo):
    return set(g(repo, "show", "--name-only", "--format=", "HEAD").splitlines())


# --- the workspace path -------------------------------------------------------------------------------
def manifest_with(ws, workspace_line):
    text = (ws.root / "env" / "manifest.toml").read_text("utf-8")
    (ws.root / "env" / "manifest.toml").write_text(text.replace('workspace = ".."\n', workspace_line), "utf-8")


def test_the_workspace_is_the_folder_the_manifest_names_relative_to_the_repository(ws):
    ctx = ws.ctx()
    assert ctx.workspace == ws.workspace and ctx.vars["WORKSPACE"] == str(ws.workspace)
    manifest_with(ws, 'workspace = "../.."\n')
    assert ws.ctx().vars["WORKSPACE"] == str(ws.base)                     # any folder that holds the repository


@pytest.mark.parametrize("line", [
    "",                                  # missing
    'workspace = ""\n',
    "workspace = 5\n",
    'workspace = "."\n',                 # the repository itself is not the workspace
    'workspace = "env"\n',               # a folder that does not contain the repository
    'workspace = "nowhere/.."\n',        # normalises to the repository
    'workspace = "../missing"\n',        # not an existing folder
    "ABS",
    "DRIVE",
])
def test_workspace_path_validation(ws, line):
    if line == "ABS":
        line = f"workspace = '{ws.workspace}'\n"                          # absolute paths are refused
    elif line == "DRIVE":
        line = "workspace = '" + "Q" + ":/x'\n"
    manifest_with(ws, line)
    with pytest.raises(es.EnvError, match="workspace"):
        ws.ctx()


def test_the_default_root_is_the_repository_holding_the_tools_not_the_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert es.find_root(None) == REPO and es.find_root(str(tmp_path)) == tmp_path


# --- repository clone targets -------------------------------------------------------------------------
def test_repositories_are_cloned_into_the_workspace_root_not_into_this_repository(tmp_path):
    bare, seed = tmp_path / "remotes" / "proj.git", tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    put(seed / "f.txt", "x\n")
    g(seed, "add", "-A")
    g(seed, "commit", "-q", "-m", "seed")
    g(seed, "push", "-q", str(bare), "main")
    w = make_ws(tmp_path, MANIFEST + f"\n[[repo]]\npath = \"proj\"\nurl = '{bare}'\n")
    assert bootstrap.main(["--root", str(w.root)], env=w.env) == 0
    assert not (w.workspace / "proj").exists()                             # dry run
    assert bootstrap.main(["--root", str(w.root), "--apply"], env=w.env) == 0
    assert (w.workspace / "proj" / "f.txt").exists() and not (w.root / "proj").exists()


def test_a_repository_path_leaving_the_workspace_is_refused(tmp_path, capsys):
    w = make_ws(tmp_path, MANIFEST + "\n[[repo]]\npath = \"../escape\"\nurl = 'unused'\n")
    assert bootstrap.main(["--root", str(w.root), "--apply"], env=w.env) == 1
    assert "refused" in capsys.readouterr().out and not (tmp_path / "escape").exists()


def test_bootstrap_renders_the_public_templates_into_the_workspace_root(pws, capsys):
    put(pws.root / "workspace" / "CLAUDE.md", "# rules\nsee ${WORKSPACE}/x\n")
    put(pws.root / "workspace" / SKILL, "# skill\n")
    assert bootstrap.main(["--root", str(pws.root), "--apply"], env=pws.env) == 0
    assert (pws.workspace / "CLAUDE.md").read_text("utf-8") == f"# rules\nsee {pws.workspace}/x\n"
    assert (pws.workspace / SKILL).read_text("utf-8") == "# skill\n"
    assert "applied rules-claude-md" in capsys.readouterr().out


# --- public entries: capture -> guarded commit -> apply -----------------------------------------------
def test_public_entries_round_trip_through_a_guarded_commit(pws, capsys):
    live = {"CLAUDE.md": f"# rules\nsee {pws.workspace}/x\n", SKILL: "# skill\n", HOOK: "print(1)\n",
            ".claude/settings.json": '{"hooks": {}}\n'}
    for name, text in live.items():
        put(pws.workspace / name, text)
    for junk in ("notes.md", "_inbox/tmp/n.md", ".claude/hooks/other.py", ".claude/settings.local.json"):
        put(pws.workspace / junk, "junk\n")                                # not named by any entry
    assert pws.hook("stop", push=es.push_repo) == 0
    out = capsys.readouterr().out
    assert "captured rules-claude-md" in out and "committed public" in out
    assert head_files(pws.root) == {f"workspace/{n}" for n in live}
    assert g(pws.root, "log", "-1", "--format=%s").startswith("envsync: stop ")
    assert "Envsync-Auto: 1" in g(pws.root, "log", "-1", "--format=%B").splitlines()
    assert (pws.root / "workspace" / "CLAUDE.md").read_text("utf-8") == "# rules\nsee ${WORKSPACE}/x\n"
    assert g(pws.root, "rev-parse", "HEAD") == g(pws.rem_pub, "rev-parse", "main")      # public push allow-list
    assert not (pws.root / "workspace" / "notes.md").exists() and not (pws.root / "workspace" / "_inbox").exists()

    for name in live:                                                       # a new machine: no live files, no state
        (pws.workspace / name).unlink()
    (pws.root / ".envsync" / "state.json").unlink()
    assert es.main(["--root", str(pws.root), "apply"], env=pws.env) == 0
    for name, text in live.items():
        assert (pws.workspace / name).read_text("utf-8") == text

    other = pws.base / "other"                                              # a remote template change is applied
    subprocess.run(["git", "clone", "-q", str(pws.rem_pub), str(other)], check=True, capture_output=True)
    put(other / "workspace" / "CLAUDE.md", "# rules v2\n")
    g(other, "add", "-A")
    g(other, "commit", "-q", "-m", "v2")
    g(other, "push", "-q")
    assert pws.hook("session-start", push=NO_PUSH) == 0
    assert (pws.workspace / "CLAUDE.md").read_text("utf-8") == "# rules v2\n"


def test_post_tool_use_on_a_root_rule_file_commits_its_template(pws):
    put(pws.workspace / "CLAUDE.md", "# rules\n")
    put(pws.workspace / "_inbox" / "n.md", "unrelated\n")
    pws.hook("post-tool-use", file_path=pws.workspace / "CLAUDE.md", push=NO_PUSH)
    assert head_files(pws.root) == {"workspace/CLAUDE.md"}                  # the entry's cycle only
    put(pws.workspace / SKILL, "# skill\n")
    pws.hook("post-tool-use", file_path=pws.workspace / SKILL, push=NO_PUSH)
    assert head_files(pws.root) == {f"workspace/{SKILL}"}
    assert g(pws.store, "log", "-1", "--format=%s") == "init"               # the private store was not touched


@pytest.mark.parametrize("miss", ["_inbox/x.md", ".claude/hooks/other.py", ".claude/settings.local.json"])
def test_post_tool_use_on_a_file_no_entry_names_is_a_miss(pws, monkeypatch, miss):
    put(pws.workspace / miss, "x\n")
    before = g(pws.root, "rev-parse", "HEAD")
    calls = []
    monkeypatch.setattr(es, "git", lambda *a, **k: calls.append(a))
    assert pws.hook("post-tool-use", file_path=pws.workspace / miss, push=NO_PUSH) == 0
    assert calls == [] and g(pws.root, "rev-parse", "HEAD") == before


def test_post_tool_use_on_a_public_auto_path_still_maps_by_its_repository_path(pws):
    put(pws.root / "CLAUDE.md", "# rules\nmore\n")                         # public_auto of the test manifest
    pws.hook("post-tool-use", file_path=pws.root / "CLAUDE.md", push=NO_PUSH)
    assert head_files(pws.root) == {"CLAUDE.md"}


def test_the_guard_still_blocks_a_raw_local_path_in_a_public_template(pws, capsys):
    put(pws.workspace / "CLAUDE.md", "see Z:" + BS + "Other" + BS + "place\n")      # no variable covers this path
    assert pws.hook("stop", push=NO_PUSH) == 0
    assert "guard blocked the commit" in capsys.readouterr().out
    assert g(pws.root, "log", "-1", "--format=%s") == "init"


@pytest.mark.parametrize("spelling", [PRIVATE_NAME, PRIVATE_NAME.lower()])
def test_a_private_value_in_a_public_file_stops_that_entry_and_is_never_named(pws, capsys, spelling):
    put(pws.workspace / "CLAUDE.md", "uses " + spelling + "\n")
    put(pws.workspace / "AGENTS.md", "# clean\n")                            # another entry is independent
    assert pws.hook("stop", push=NO_PUSH) == 0
    out = capsys.readouterr().out
    assert "REFUSED rules-claude-md" in out and "CLAUDE.md" in out
    assert PRIVATE_NAME.lower() not in out.lower() and "PROJ_A" not in out    # neither the value nor its variable name
    assert head_files(pws.root) == {"workspace/AGENTS.md"} and not (pws.root / "workspace" / "CLAUDE.md").exists()
    assert es.main(["--root", str(pws.root), "status"], env=pws.env) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert (pws.workspace / "CLAUDE.md").read_text("utf-8") == "uses " + spelling + "\n"      # live file untouched


def test_a_public_entry_never_renders_a_private_variable(pws):
    put(pws.root / "workspace" / "CLAUDE.md", "uses ${PROJ_A}\n")           # a template naming a [private] variable
    res = es.reconcile_all(pws.ctx(), ids=["rules-claude-md"])
    assert [r.action for r in res] == ["error"] and "PROJ_A" in res[0].detail
    assert not (pws.workspace / "CLAUDE.md").exists()


def test_a_public_entry_needs_no_private_store(tmp_path):
    w = make_ws(tmp_path, MANIFEST + PUBLIC_ENTRIES)
    w.write_local(store=False)
    put(w.workspace / "CLAUDE.md", "# rules\n")
    res = es.reconcile_all(w.ctx())
    assert {(r.entry, r.action) for r in res} >= {("rules-claude-md", "capture"), ("-", "skip")}
    assert json.loads((w.root / ".envsync" / "state.json").read_text("utf-8"))["entries"]["rules-claude-md"]


def test_the_stores_entry_field_must_be_public_or_private(tmp_path):
    entry = '\n[[entry]]\nid = "odd"\nstore = "shared"\nlive = "${WORKSPACE}/x.md"\n'
    w = make_ws(tmp_path, MANIFEST + entry)
    with pytest.raises(es.EnvError, match="store must be"):
        w.ctx()
