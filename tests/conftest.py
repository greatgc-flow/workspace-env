"""Shared fixtures: an isolated git environment and a throwaway workspace with two repositories.

Nothing here touches the network or the real configuration: remotes are local bare repositories, `gh` is injected,
and every path lives under pytest's tmp_path. Values that the guard would flag (paths, e-mail shapes, token shapes)
are built at run time from pieces so that this repository's own files stay clean.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import envsync as es  # noqa: E402,F401

BS = chr(92)
WIN = "Q:" + BS + "Fix" + BS + "Proj"            # a Windows-looking path, used only as a variable value
WIN2 = "Q:" + BS + "Moved" + BS + "Proj"
NOREPLY = "1+tester" + "@" + "users.noreply.github.com"
PRIVATE_NAME = "Secret" + "Lab"                  # a [private] value
GH_PRIVATE = lambda args: (0, json.dumps({"visibility": "PRIVATE"}))   # noqa: E731
GH_PUBLIC = lambda args: (0, json.dumps({"visibility": "PUBLIC"}))     # noqa: E731
NO_PUSH = lambda ctx, which: None                                      # noqa: E731

MANIFEST = """schema = 1
workspace = ".."
env_vars = ["HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]
public_auto = ["CLAUDE.md", "AGENTS.md", ".claude/settings.json", ".claude/hooks/*.py", ".claude/skills/*/SKILL.md"]

[[entry]]
id = "claude-settings"
live = "${CLAUDE_CONFIG_DIR}/settings.json"

[[entry]]
id = "claude-memory"
live = "${CLAUDE_CONFIG_DIR}/projects/${CLAUDE_PROJECT_SLUG}/memory"
kind = "dir"
include = ["*.md"]

[[entry]]
id = "codex-config"
live = "${CODEX_HOME}/config.toml"
"""


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    """Identical git behaviour everywhere: no system or global config, a noreply identity."""
    for k, v in {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                 "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": NOREPLY,
                 "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": NOREPLY}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ENVSYNC_DISABLE", raising=False)


def g(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert p.returncode == 0, f"git {args}: {p.stderr}"
    return p.stdout.strip()


def acts(results):
    return {(r.entry, r.member): r.action for r in results}


def make_link(link: Path, target: Path):
    """Directory junction on Windows (no privilege needed), symlink elsewhere; skip when not possible."""
    try:
        if sys.platform == "win32":
            p = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
            if p.returncode:
                pytest.skip("cannot create a junction here")
        else:
            link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create a link here")


class WS:
    """A workspace folder `<base>/ws` that holds the repository `workspace-env` (root), a private store repository,
    their bare remotes and a throwaway HOME."""

    def __init__(self, base: Path):
        self.base = base
        self.workspace = base / "ws"
        self.root, self.store = self.workspace / "workspace-env", base / "store"
        self.rem_pub, self.rem_store = base / "remotes" / "ws.git", base / "remotes" / "store.git"
        self.home, self.cfg, self.codex = base / "home", base / "cfg", base / "codex"
        self.env = {"HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.cfg), "CODEX_HOME": str(self.codex),
                    "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_PROJECT_DIR": str(self.workspace)}

    def write_local(self, vars=None, private=None, store=True):
        lines = []
        if store:
            lines += [f"private_store = '{self.store}'", f"private_remote = '{self.rem_store}'"]
        lines += ["[vars]", "CLAUDE_PROJECT_SLUG = 'slug'"]
        lines += [f"{k} = '{v}'" for k, v in (vars or {}).items()]
        lines += ["[private]", f"PROJ_A = '{PRIVATE_NAME}'"]
        lines += [f"{k} = '{v}'" for k, v in (private or {}).items()]
        (self.root / "local.toml").write_text("\n".join(lines) + "\n", "utf-8")

    def ctx(self, run_gh=None):
        return es.load_ctx(self.root, self.env, run_gh or GH_PRIVATE)

    def tpl(self, eid, name):
        return self.store / "files" / eid / name

    def hook(self, event, file_path=None, push=es.push_repo, run_gh=GH_PRIVATE, cwd=None, env=None):
        data = {"cwd": str(cwd or self.workspace)}
        if file_path:
            data["tool_input"] = {"file_path": str(file_path)}
        return es.main(["--root", str(self.root), "hook", event], env=env or self.env, stdin=json.dumps(data),
                       run_gh=run_gh, push=push)

    def clone_store(self, name="other"):
        dest = self.base / name
        subprocess.run(["git", "clone", "-q", str(self.rem_store), str(dest)], check=True, capture_output=True)
        return dest


def make_ws(base: Path, manifest: str = MANIFEST) -> WS:
    w = WS(base)
    for d in (w.home, w.cfg, w.codex, w.base / "remotes", w.root / "env", w.store):
        d.mkdir(parents=True, exist_ok=True)
    for bare in (w.rem_pub, w.rem_store):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    (w.root / "env" / "manifest.toml").write_text(manifest, "utf-8")
    (w.root / ".gitignore").write_text("/.envsync/\n/local.toml\n", "utf-8")
    (w.root / "CLAUDE.md").write_text("# rules\n", "utf-8")
    (w.root / "AGENTS.md").write_text("# agents\n", "utf-8")
    (w.store / "README.md").write_text("store\n", "utf-8")
    for repo, rem in ((w.root, w.rem_pub), (w.store, w.rem_store)):
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        g(repo, "remote", "add", "origin", str(rem))
        g(repo, "add", "-A")
        g(repo, "commit", "-q", "-m", "init")
        g(repo, "push", "-q", "-u", "origin", "main")
    w.write_local()
    return w


@pytest.fixture
def ws(tmp_path, monkeypatch):
    w = make_ws(tmp_path)
    for k, v in w.env.items():                      # child processes (git hooks) see the same environment
        monkeypatch.setenv(k, v)
    return w
