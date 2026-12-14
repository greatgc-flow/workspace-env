"""Bootstrap (dry run by default) and the installed git hooks (design: Bootstrap, Guard placement)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import MANIFEST, PRIVATE_NAME, g, make_ws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bootstrap  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
HOOKS = ("pre-commit", "commit-msg", "pre-push")


@pytest.fixture
def boot(tmp_path, monkeypatch):
    """A workspace with a manifest that lists one project repository, no local.toml and no hooks."""
    bare = tmp_path / "remotes" / "proj.git"
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "f.txt").write_text("x\n", "utf-8")
    g(seed, "add", "-A")
    g(seed, "commit", "-q", "-m", "seed")
    g(seed, "push", "-q", str(bare), "main")
    manifest = MANIFEST + f"\n[[repo]]\npath = \"proj\"\nurl = '{bare}'\n"
    w = make_ws(tmp_path, manifest)
    (w.root / "local.toml").unlink()
    (w.root / "env" / "local.example.toml").write_text((REPO / "env" / "local.example.toml").read_text("utf-8"), "utf-8")
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    return w


def test_dry_run_changes_nothing_and_says_what_it_would_do(boot, capsys):
    rc = bootstrap.main(["--root", str(boot.root)], env=boot.env)
    out = capsys.readouterr().out
    assert rc == 1 and "dry run" in out and "proj: would clone" in out and "local.toml: would create" in out
    assert "CLAUDE_PROJECT_SLUG" in out                                   # the undefined variable is named
    assert not (boot.workspace / "proj").exists() and not (boot.root / "local.toml").exists()
    assert not (boot.root / ".git" / "hooks" / "pre-commit").exists() and not (boot.root / ".envsync").exists()


def test_apply_clones_creates_local_toml_and_stops_on_undefined_variables(boot, capsys):
    rc = bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env)
    out = capsys.readouterr().out
    assert rc == 1 and (boot.workspace / "proj" / "f.txt").exists() and (boot.root / "local.toml").exists()
    assert "undefined variables" in out and "CLAUDE_PROJECT_SLUG" in out
    assert not (boot.root / ".git" / "hooks" / "pre-commit").exists()      # stopped before the hooks


def test_second_apply_installs_the_hooks_in_both_repositories(boot, capsys):
    boot.write_local()
    assert bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env) == 0
    for repo in (boot.root, boot.store):
        for name in HOOKS:
            text = (repo / ".git" / "hooks" / name).read_text("utf-8")
            assert "envsync-managed" in text and f"tools/git-hooks/{name}" in text
    assert "ENVSYNC_STORE=private" in (boot.store / ".git" / "hooks" / "pre-push").read_text("utf-8")
    assert bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env) == 0       # idempotent


def test_an_existing_foreign_hook_is_never_overwritten(boot, capsys):
    boot.write_local()
    hook = boot.root / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho mine\n", "utf-8")
    rc = bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env)
    assert rc == 1 and hook.read_text("utf-8") == "#!/bin/sh\necho mine\n"
    assert "different hook exists" in capsys.readouterr().out
    assert (boot.root / ".git" / "hooks" / "commit-msg").exists()


def test_a_refused_identity_stops_bootstrap_with_a_clear_message(boot, monkeypatch, capsys):
    boot.write_local()
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "real" + "@" + "example.org")
    rc = bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env)
    assert rc == 1 and "noreply" in capsys.readouterr().out
    assert not (boot.root / ".git" / "hooks" / "pre-commit").exists()


def test_apply_restores_templates_to_live_files(boot, capsys):
    boot.write_local()
    (boot.store / "files" / "claude-settings").mkdir(parents=True)
    (boot.store / "files" / "claude-settings" / "settings.json").write_text('{"a": 1}', "utf-8")
    assert bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env) == 0
    assert (boot.cfg / "settings.json").read_text("utf-8") == '{"a": 1}'
    assert "applied claude-settings" in capsys.readouterr().out


def test_uninstall_nothing_installed(boot, capsys):
    assert bootstrap.main(["--root", str(boot.root), "--uninstall"], env=boot.env) == 0
    assert "nothing installed" in capsys.readouterr().out


PUBLIC = "".join(f'\n[[entry]]\nid = "p{i}"\nstore = "public"\nlive = "${{WORKSPACE}}/{f}"\n'
                 for i, f in enumerate(("CLAUDE.md", ".claude/hooks/h.py")))


def test_uninstall_dry_run_apply_and_purge(tmp_path, monkeypatch, capsys):
    w = make_ws(tmp_path, MANIFEST + PUBLIC)
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    for f in ("CLAUDE.md", ".claude/hooks/h.py"):
        (w.root / "workspace" / f).parent.mkdir(parents=True, exist_ok=True)
        (w.root / "workspace" / f).write_text("rules\n", "utf-8")
    g(w.root, "add", "-A")
    g(w.root, "commit", "-q", "-m", "templates")
    g(w.root, "push", "-q")
    assert bootstrap.main(["--root", str(w.root), "--apply"], env=w.env) == 0
    live, nested, hook = w.workspace / "CLAUDE.md", w.workspace / ".claude/hooks/h.py", w.root / ".git/hooks/pre-commit"
    assert live.exists() and nested.exists() and hook.exists()
    (w.root / ".envsync/backups").mkdir(parents=True, exist_ok=True)
    (w.root / ".envsync/keep.toml").write_text("keep\n", "utf-8")
    (w.root / ".envsync/pending.json").write_text('{"x": 1}', "utf-8")
    assert bootstrap.main(["--root", str(w.root), "--uninstall", "--apply"], env=w.env) == 1
    assert "pending work" in capsys.readouterr().out and hook.exists()
    (w.root / ".envsync/pending.json").write_text("{}", "utf-8")
    assert bootstrap.main(["--root", str(w.root), "--uninstall"], env=w.env) == 0
    assert live.exists() and hook.exists() and "would remove" in capsys.readouterr().out
    assert bootstrap.main(["--root", str(w.root), "--uninstall", "--apply"], env=w.env) == 0
    assert not live.exists() and not hook.exists() and not (w.workspace / ".claude").exists()
    assert (w.root / "local.toml").exists() and (w.root / ".envsync/backups").exists()
    assert (w.root / ".envsync/keep.toml").exists()
    assert not (w.root / ".envsync/pending.json").exists() and w.store.exists()
    monkeypatch.setattr(bootstrap.es, "reconcile_all", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sync check ran")))
    assert bootstrap.main(["--root", str(w.root), "--uninstall", "--apply", "--purge"], env=w.env) == 0
    assert not (w.root / "local.toml").exists() and (w.root / ".envsync/keep.toml").exists()
    shutil.rmtree(w.root / ".envsync")                        # only the unknown file (and lock) remained
    assert bootstrap.main(["--root", str(w.root), "--uninstall"], env=w.env) == 0
    assert "nothing installed" in capsys.readouterr().out


# --- the installed hooks really guard -----------------------------------------------------------------
@pytest.fixture
def hooked(boot):
    if shutil.which("sh") is None:
        pytest.skip("no sh on PATH")
    shutil.copytree(REPO / "tools", boot.root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    boot.write_local()
    assert bootstrap.main(["--root", str(boot.root), "--apply"], env=boot.env) == 0
    return boot


def commit(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "commit", "-q", *args], capture_output=True, text=True)


def test_pre_commit_and_commit_msg_hooks_block_a_leak(hooked):
    root = hooked.root
    (root / "notes.txt").write_text("leak " + PRIVATE_NAME + "\n", "utf-8")
    g(root, "add", "notes.txt")
    p = commit(root, "-m", "add notes")
    assert p.returncode != 0 and "private value PROJ_A" in p.stderr and PRIVATE_NAME not in p.stderr
    (root / "notes.txt").write_text("clean\n", "utf-8")
    g(root, "add", "notes.txt")
    assert commit(root, "-m", "mention " + PRIVATE_NAME).returncode != 0          # commit-msg
    assert commit(root, "-m", "add notes").returncode == 0


def test_pre_push_hook_scans_every_outgoing_commit(hooked):
    root = hooked.root
    tip = g(hooked.rem_pub, "rev-parse", "main")
    (root / "a.txt").write_text("leak " + PRIVATE_NAME + "\n", "utf-8")
    g(root, "add", "a.txt")
    assert commit(root, "--no-verify", "-m", "one").returncode == 0               # bypassed locally on purpose
    (root / "a.txt").write_text("clean\n", "utf-8")
    g(root, "add", "a.txt")
    assert commit(root, "-m", "two").returncode == 0                             # the tip is clean
    p = subprocess.run(["git", "-C", str(root), "push", "-q", "origin", "main"], capture_output=True, text=True)
    assert p.returncode != 0 and g(hooked.rem_pub, "rev-parse", "main") == tip
    g(root, "reset", "-q", "--hard", tip)
    (root / "b.txt").write_text("clean\n", "utf-8")
    g(root, "add", "b.txt")
    assert commit(root, "-m", "clean").returncode == 0
    p = subprocess.run(["git", "-C", str(root), "push", "-q", "origin", "main"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
