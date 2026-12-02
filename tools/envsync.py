#!/usr/bin/env python3
"""envsync: capture and restore a workspace's AI environment through git.

The spec is docs/design.md (section names are cited in the comments below).
Subcommands: status | sync | capture | apply | guard | hook <event> | push.
Exit codes: 0 ok, 1 findings or conflicts, 2 usage or configuration error.
Standard library only, Python >= 3.11.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, NamedTuple

# --- constants (design: Manifest, Variables, Sync state) ---------------------------------------
DENY = ("auth.json", "*credentials*", "*.pem", "*.key", "*token*", "*.sqlite*", "history.jsonl",
        "settings.local.json")
ID_RE = re.compile(r"[a-z0-9-]+")
VAR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
PLACEHOLDER = re.compile(r"\$\$\{|\$\{([A-Za-z_][A-Za-z0-9_]*)(?::([a-z,]+))?\}")
MODS = ("fwd", "esc", "lower")
SPELLINGS = ((), ("fwd",), ("esc",), ("lower",), ("lower", "fwd"), ("lower", "esc"))  # simplest first
MIN_VALUE_LEN = 3          # shorter values are never treated as private or turned into placeholders
BACKUPS_KEPT = 20
LOCK_WAIT = 10             # seconds SessionStart and Stop wait for the lock
FETCH_TIMEOUT = 10
AUTO_PREFIX = "envsync: "
AUTO_TRAILER = "Envsync-Auto: 1"


class EnvError(Exception):
    """Usage or configuration error (exit 2)."""


class EntryError(Exception):
    """One entry or member cannot be processed: reported, the rest continues (exit 1)."""


class GitError(Exception):
    pass


# --- small helpers -----------------------------------------------------------------------------
def sha(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def norm(p) -> str:
    return os.path.normcase(os.path.abspath(p))


def is_within(path, root) -> bool:
    p, r = norm(path), norm(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except (IsADirectoryError, PermissionError) as e:
        raise EntryError(f"{path.name}: cannot read ({e.__class__.__name__})") from None


def is_reparse(path) -> bool:
    """Symlink, junction or other reparse point (os.path.isjunction needs 3.12, so test the attribute)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


ENVDIR = ".envsync"


def mkdir_for(path: Path) -> None:
    """mkdir -p. Everything under .envsync (state, backups, conflicts, lock) is created owner-only (0700 per level,
    and .envsync itself is tightened), so other local users cannot read private bytes through a traversable workspace."""
    if ENVDIR not in path.parts:
        path.mkdir(parents=True, exist_ok=True)
        return
    todo, p = [], path
    while not p.exists() and p != p.parent:
        todo.append(p)
        p = p.parent
    for d in reversed(todo):
        d.mkdir(mode=0o700, exist_ok=True)
    if os.name != "nt":
        os.chmod(Path(*path.parts[:path.parts.index(ENVDIR) + 1]), 0o700)


def write_private(path: Path, data: bytes) -> None:
    """Write a file owner-only (0600), also when it already exists with a wider mode."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    if os.name != "nt":
        os.chmod(path, 0o600)


def make_tmp(path: Path, data: bytes) -> Path:
    """A unique temp file created exclusively beside the target (never a fixed name, never through a link)."""
    mkdir_for(path.parent)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".envsync.tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            shutil.copymode(path, tmp)         # an existing target keeps its mode
        except OSError:
            pass                               # a new file keeps mkstemp's owner-only mode (0600 on POSIX)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def write_atomic(path: Path, data: bytes) -> None:
    if is_reparse(path):
        raise EntryError(f"{path.name}: the target is a symlink or reparse point; refused")
    tmp = make_tmp(path, data)
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def mask(s: str) -> str:
    return s[:4] + "***"


# --- path safety (design: Manifest, Path safety) -----------------------------------------------
def refuse_dotdot(raw: str, what: str = "path") -> None:
    """A raw `..` segment is refused before any normalisation."""
    if any(seg == ".." for seg in re.split(r"[\\/]", raw)):
        raise EntryError(f"{what}: '..' segments are refused")


def reparse_in_chain(path, root) -> Path | None:
    """First symlink/junction/reparse point on the path or an ancestor below root (root itself is the trust anchor)."""
    p = Path(os.path.abspath(path))
    while is_within(p, root) and norm(p) != norm(root):
        if is_reparse(p):
            return p
        if p.parent == p:
            break
        p = p.parent
    return None


def safe_path(raw: str, path: Path, root: Path, what: str) -> None:
    refuse_dotdot(raw, what)
    if not is_within(path, root):
        raise EntryError(f"{what}: outside its root")
    bad = reparse_in_chain(path, root)
    if bad:
        raise EntryError(f"{what}: {bad.name} is a symlink, junction or reparse point")


def check_roots_disjoint(root: Path, store: Path) -> None:
    envdir = root / ".envsync"
    for a, b, label in ((store, root, "the private store lies inside the public tree"),
                        (root, store, "the public tree lies inside the private store"),
                        (store, envdir, "the private store lies inside .envsync"),
                        (envdir, store, ".envsync lies inside the private store")):
        if is_within(a, b) and not (a == store and b == root and ignored_clone(root, store)):
            raise EnvError(f"roots overlap: {label}")


def git_ignored(root: Path, rel: str) -> bool:
    """True when the public repository ignores this path (check-ignore refuses the literal pathspec magic)."""
    try:
        return git(root, "check-ignore", "-q", rel, env={"GIT_LITERAL_PATHSPECS": "0"}, check=False).returncode == 0
    except GitError:
        return False


def ignored_clone(root: Path, store: Path) -> bool:
    """A private store inside the public tree is allowed only as its own clone that the public repository ignores
    (owner rule: every repository worked on from the workspace is cloned under its root). The destination directory
    itself must be ignored (asked with and without a trailing slash, never through a child path), also before it is
    cloned (cold bootstrap); after the clone the separate-checkout checks run on the real thing."""
    try:
        rel = store.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return False
    return git_ignored(root, rel) or git_ignored(root, rel + "/")


def real(p) -> str:
    return os.path.normcase(os.path.realpath(p))


def check_store_static(root: Path, store: Path) -> None:
    """The private store must be a real, separate clone (no git needed): .git is a directory (not a linked
    worktree), and neither the store nor its .git resolves, through links or junctions, to the public repository."""
    if not store.exists():
        return                                     # not cloned yet: bootstrap checks again after cloning
    if not (store / ".git").is_dir():
        raise EnvError("private_store must be its own clone: its .git is not a directory (linked worktree?)")
    if real(store) == real(root) or real(store / ".git") == real(root / ".git"):
        raise EnvError("private_store is the public repository (alias through a link or junction)")
    check_roots_disjoint(Path(real(root)), Path(real(store)))


def check_store_separate(ctx: "Ctx") -> None:
    """Git-level check: own git dir, own work tree and own hooks directory (else one guard would replace the other)."""
    if not ctx.store or not (ctx.store / ".git").exists() or not (ctx.root / ".git").exists():
        return

    def info(repo: Path):
        top = real(gout(repo, "rev-parse", "--show-toplevel"))
        gd = real(gout(repo, "rev-parse", "--absolute-git-dir"))
        hooks = real(os.path.join(repo, gout(repo, "rev-parse", "--git-path", "hooks")))
        return gd, top, hooks

    for a, b, what in zip(info(ctx.root), info(ctx.store), ("git directory", "work tree", "hooks directory")):
        if a == b:
            raise EnvError(f"private_store shares the public repository's {what}; it must be a separate clone")


def deny_listed(name: str) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, pat) for pat in DENY)


# --- manifest and local.toml (design: Manifest, Variables) -------------------------------------
def load_toml(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise EnvError(f"{path.name}: not found") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as e:
        raise EnvError(f"{path.name}: {e}") from None


def load_manifest(root: Path) -> dict:
    data = load_toml(root / "env" / "manifest.toml")
    if data.get("schema") != 1:
        raise EnvError("manifest: schema must be 1")
    env_vars = data.get("env_vars", [])
    public = data.get("public_auto", [])
    if "guard" in data:
        raise EnvError("manifest: [guard] allow was removed; the guard has no exemptions")
    for name, val in (("env_vars", env_vars), ("public_auto", public)):
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise EnvError(f"manifest: {name} must be a list of strings")
    if not all(VAR_RE.fullmatch(v) for v in env_vars):
        raise EnvError("manifest: env_vars holds an invalid variable name")
    for pat in public:
        if pat.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", pat) or "**" in pat or "\\" in pat:
            raise EnvError(f"manifest: public_auto pattern {pat!r} must be relative, with one-level globs only")
        if fnmatch.fnmatch("workspace", pat.split("/")[0]):          # the case rule of match_public (Windows: any case)
            raise EnvError(f"manifest: public_auto pattern {pat!r} may select workspace/ (public templates belong to "
                           "their entries)")
    ws = data.get("workspace")
    if not isinstance(ws, str) or not ws or os.path.isabs(ws) or ws.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", ws):
        raise EnvError("manifest: workspace must be a relative path (the workspace root, relative to this repository)")
    repos, entries, seen = data.get("repo", []), data.get("entry", []), set()
    for r in repos:
        if not isinstance(r.get("path"), str) or not isinstance(r.get("url"), str):
            raise EnvError("manifest: every [[repo]] needs path and url")
    for e in entries:
        eid = e.get("id", "")
        if not ID_RE.fullmatch(str(eid)) or eid in seen:
            raise EnvError(f"manifest: entry id {eid!r} is invalid or duplicated")
        seen.add(eid)
        if not isinstance(e.get("live"), str):
            raise EnvError(f"manifest: entry {eid} needs a live path")
        if e.get("kind", "file") not in ("file", "dir"):
            raise EnvError(f"manifest: entry {eid} kind must be file or dir")
        if e.get("store", "private") not in ("public", "private"):
            raise EnvError(f"manifest: entry {eid} store must be public or private")
        inc = e.get("include", ["*"])
        if not isinstance(inc, list) or not all(isinstance(x, str) and not re.search(r"[\\/]", x) for x in inc):
            raise EnvError(f"manifest: entry {eid} include must be a list of flat globs (no path separators)")
        if e.get("store", "private") == "public" and (e.get("kind", "file") != "file" or "include" in e
                                                      or re.search(r"[*?\[\]]", e["live"])):
            raise EnvError(f"manifest: public entry {eid} must name one file (no kind = dir, include or glob)")
    lives = [re.sub(r"[\\/]+", "/", e["live"]).lower() for e in entries]
    if len(set(lives)) != len(lives):
        raise EnvError("manifest: a live path is listed by two entries")
    return {"env_vars": env_vars, "public_auto": public, "repos": repos, "entries": entries, "workspace": ws}


def workspace_path(root: Path, manifest: dict) -> Path:
    """The workspace root: a plain folder that holds this repository (manifest `workspace`, relative to the
    repository). A workspace root inside any git checkout (its own `.git` marker, or an ancestor's) could receive rendered
    private files as untracked files of that checkout: refused."""
    ws = Path(os.path.abspath(root / (manifest.get("workspace") or "")))
    if not ws.is_dir() or norm(ws) == norm(root) or not is_within(root, ws):
        raise EnvError("manifest: workspace must be an existing folder that contains this repository")
    # the way git itself finds a checkout (the nearest `.git` file or folder upward); no git process, because the
    # hook gate runs this before any git operation, and no failure mode of git (ownership, ceilings) can hide a checkout
    if any((p / ".git").exists() for p in (ws, *ws.parents)):
        raise EnvError("the workspace root lies inside a git checkout (a .git marker here or in a parent folder); "
                       "it must be a plain folder")
    return ws


def entry_store(e: dict) -> str:
    return e.get("store", "private")


def load_local(root: Path, lenient: bool = False) -> dict:
    """local.toml with its includes. Tables vars/private merge; a name with two values is an error. A missing include
    is an error, except for bootstrap's first load (lenient): the file may live in the private store it is about to
    clone, and the strict load after the clone fails closed."""
    out = {"store": None, "remote": None, "public_remote": None, "vars": {}, "private": {}}
    path = root / "local.toml"
    if not path.exists():
        return out
    data = load_toml(path)
    out["store"] = data.get("private_store") or None
    out["remote"] = data.get("private_remote") or None
    out["public_remote"] = data.get("public_remote") or None      # optional; else recorded on first use
    seen: set[str] = set()

    def merge(d: dict, base: Path, depth: int) -> None:
        for table in ("vars", "private"):
            for k, v in (d.get(table) or {}).items():
                if not VAR_RE.fullmatch(k) or not isinstance(v, str):
                    raise EnvError(f"local: [{table}] {k!r} must be a NAME = \"string\"")
                if table == "private" and re.search(r"[\r\n]", v):
                    raise EnvError(f"local: [private] {k} must be a single line")      # the key only, never the value
                if out[table].get(k, v) != v:
                    raise EnvError(f"local: variable {k} is defined twice with different values")
                out[table][k] = v
        for inc in d.get("include") or []:
            try:
                refuse_dotdot(inc, "include")
            except EntryError as e:
                raise EnvError(f"local: {e}") from None
            p = Path(inc) if os.path.isabs(inc) else base / inc
            if norm(p) in seen or depth >= 3 or (lenient and not p.exists()):
                continue
            seen.add(norm(p))
            merge(load_toml(p), p.parent, depth + 1)

    merge(data, root, 0)
    return out


def resolve_vars(workspace: Path, manifest: dict, local: dict, env) -> tuple[dict, set]:
    """WORKSPACE, then env_vars, then [vars] and [private] (and includes). Empty values count as undefined."""
    values = {"WORKSPACE": str(workspace)}

    def add(name: str, val: str) -> None:
        if val and values.get(name, val) != val:
            raise EnvError(f"variable {name} is defined twice with different values")
        if val:
            values[name] = val

    for name in manifest["env_vars"]:
        add(name, env.get(name) or (env.get("USERPROFILE", "") if name == "HOME" else ""))
    for table in ("vars", "private"):
        for k, v in local[table].items():
            add(k, v)
    return values, {k for k, v in local["private"].items() if v}


@dataclass
class Ctx:
    root: Path
    manifest: dict
    local: dict
    vars: dict
    private: set
    store: Path | None
    env: object
    run_gh: Callable
    stamp: str = field(default_factory=utc_stamp)
    after_tmp: Callable | None = None      # test seam: called between writing the temp file and the re-check
    captured: dict = field(default_factory=dict)   # template path -> hash of the bytes a capture wrote (None = deleted)

    @property
    def envdir(self) -> Path:
        return self.root / ".envsync"

    @property
    def workspace(self) -> Path:
        return workspace_path(self.root, self.manifest)


def load_ctx(root: Path, env=None, run_gh: Callable | None = None, lenient: bool = False) -> Ctx:
    """`root` is this repository; the workspace root is the manifest's `workspace` (a folder above it)."""
    root = Path(os.path.abspath(root))
    env = os.environ if env is None else env
    manifest, local = load_manifest(root), load_local(root, lenient)
    values, private = resolve_vars(workspace_path(root, manifest), manifest, local, env)
    store = None
    if local["store"]:
        try:
            refuse_dotdot(local["store"], "private_store")
        except EntryError as e:
            raise EnvError(str(e)) from None
        if not os.path.isabs(local["store"]):
            raise EnvError("private_store must be an absolute path")
        store = Path(os.path.abspath(local["store"]))
        check_roots_disjoint(root, store)
        check_store_static(root, store)
    ctx = Ctx(root, manifest, local, values, private, store, env, run_gh or default_gh)
    check_entry_paths(ctx)
    return ctx


def find_root(arg: str | None) -> Path:
    """--root, else the repository this file belongs to (never the cwd)."""
    if arg:
        return Path(os.path.abspath(arg))
    top = Path(__file__).resolve().parents[1]
    if (top / "env" / "manifest.toml").is_file():
        return top
    raise EnvError("no env/manifest.toml beside tools/; use --root")


# --- placeholders and round trip (design: Placeholders and round trip) --------------------------
def apply_mods(value: str, mods) -> str:
    if "fwd" in mods:
        value = value.replace("\\", "/")
    if "esc" in mods:
        value = value.replace("\\", "\\\\")
    if "lower" in mods:
        value = value.lower()
    return value


def spellings(value: str) -> dict[str, str]:
    """Modifier string -> rendered text, simplest spelling first."""
    return {",".join(m): apply_mods(value, set(m)) for m in SPELLINGS}


def render(text: str, vars_: dict) -> str:
    def sub(m):
        if m.group(0) == "$${":
            return "${"
        name, mods = m.group(1), m.group(2)
        if name not in vars_:
            raise EntryError(f"undefined variable {name}")
        ms = set(mods.split(",")) if mods else set()
        if not ms <= set(MODS):
            raise EntryError(f"unknown modifier in ${{{name}:{mods}}}")
        return apply_mods(vars_[name], ms)
    return PLACEHOLDER.sub(sub, text)


def referenced_vars(text: str) -> set[str]:
    return {m.group(1) for m in PLACEHOLDER.finditer(text) if m.group(1)}


def undefined_vars(ctx: Ctx) -> list[str]:
    names: set[str] = set()
    for e in ctx.manifest["entries"]:
        names |= referenced_vars(e["live"])
    return sorted(n for n in names if n not in ctx.vars)


def candidates(vars_: dict) -> list[tuple[str, str]]:
    """(rendered text, placeholder) for every variable and spelling, longest text first."""
    best: dict[str, str] = {}
    for name in sorted(vars_):
        if len(vars_[name]) < MIN_VALUE_LEN:
            continue
        for mods, text in spellings(vars_[name]).items():
            best.setdefault(text, "${%s%s}" % (name, ":" + mods if mods else ""))
    return sorted(best.items(), key=lambda kv: (-len(kv[0]), kv[0]))


def check_collisions(vars_: dict) -> None:
    """Two variables whose spellings agree case-insensitively would make the placeholder a guess."""
    seen: dict[str, str] = {}
    for name in sorted(vars_):
        if len(vars_[name]) < MIN_VALUE_LEN:
            continue
        for text in {t.lower() for t in spellings(vars_[name]).values()}:
            other = seen.setdefault(text, name)
            if other != name:
                raise EnvError(f"variables {other} and {name} render to the same text; "
                               "capture would have to guess the placeholder")


def to_template(text: str, vars_: dict) -> str:
    cands = candidates(vars_)
    lookup = dict(cands)
    alts = [r"\$\{"] + [f"(?:{re.escape(t)})(?![A-Za-z0-9_-])" for t, _ in cands]
    rx = re.compile("|".join(alts))
    return rx.sub(lambda m: "$${" if m.group(0) == "${" else lookup[m.group(0)], text)


def capture_text(text: str, vars_: dict) -> str:
    """Live text -> template, or EntryError when render(template) would not give the live text back."""
    tpl = to_template(text, vars_)
    if render(tpl, vars_) != text:
        raise EntryError("not round-trippable; nothing written")
    return tpl


# --- entries ------------------------------------------------------------------------------------
class Entry(NamedTuple):
    id: str
    kind: str
    live: Path
    tpl: Path
    include: tuple
    prefix: str          # repository-relative template directory (files/<id> or workspace[/...]): the pending-capture key
    public: bool = False


def entry_vars(ctx: Ctx, ent: Entry) -> dict:
    """Variables an entry's templates may use. A public entry never gets a [private] value: a placeholder name could
    itself name a private project, so public text carries no trace of one."""
    return {k: v for k, v in ctx.vars.items() if k not in ctx.private} if ent.public else ctx.vars


def match_include(name: str, include) -> bool:
    return any(fnmatch.fnmatch(name, pat) for pat in include)


def match_public(rel: str, patterns) -> bool:
    segs = rel.split("/")
    return any(len(p.split("/")) == len(segs) and all(fnmatch.fnmatch(s, g) for s, g in zip(segs, p.split("/")))
               for p in patterns)


def live_location(ctx: Ctx, e: dict) -> tuple[Path, Path]:
    """(live path, live root) of a manifest entry; the path must start with ${VAR}, the root."""
    raw = e["live"]
    refuse_dotdot(raw, f"{e['id']}: live path")
    m = re.match(r"\$\{([A-Za-z_]\w*)\}(?=[\\/]|$)", raw)
    if not m:
        raise EntryError(f"{e['id']}: live path must start with a ${{VAR}} root")
    if m.group(1) not in ctx.vars:
        raise EntryError(f"{e['id']}: undefined variable {m.group(1)}")
    rendered = render(raw, ctx.vars)
    refuse_dotdot(rendered, f"{e['id']}: live path")
    return Path(os.path.abspath(rendered)), Path(os.path.abspath(ctx.vars[m.group(1)]))


def public_template(ctx: Ctx, e: dict, live: Path, live_root: Path) -> str:
    """Repository-relative template directory of a public (single file) entry: its live path under the workspace,
    mirrored below workspace/. The live file must lie outside this repository and the private store (real path)."""
    real_live = os.path.realpath(live)
    if any(is_within(real_live, os.path.realpath(r)) for r in (ctx.root, ctx.store) if r):
        raise EntryError(f"{e['id']}: a public entry's live path lies inside this repository or the private store; refused")
    if norm(live_root) != norm(ctx.workspace):
        raise EntryError(f"{e['id']}: a public entry's live path must start with the WORKSPACE variable")
    rel = os.path.relpath(live, ctx.workspace).replace(os.sep, "/").rpartition("/")[0]
    return f"workspace/{rel}" if rel else "workspace"


def public_map(ctx: Ctx) -> dict[str, str]:
    """Template path (repository-relative) -> entry id for every public entry: one path, one entry."""
    out: dict[str, str] = {}
    for e in ctx.manifest["entries"]:
        if entry_store(e) == "public":
            live, root = live_location(ctx, e)
            out[f"{public_template(ctx, e, live, root)}/{live.name}"] = e["id"]
    return out


def check_entry_paths(ctx: Ctx) -> None:
    """Configuration errors that refuse the whole load: a public entry outside the workspace or inside this repository
    or the private store, and one resolved live path listed by two entries."""
    seen: dict[str, str] = {}
    for e in ctx.manifest["entries"]:
        try:
            live, root = live_location(ctx, e)
            if entry_store(e) == "public":
                public_template(ctx, e, live, root)
        except EntryError as ex:
            if entry_store(e) == "public":
                raise EnvError(str(ex)) from None
            continue                                  # a private entry reports its own error
        key = real(live)
        if seen.setdefault(key, e["id"]) != e["id"]:
            raise EnvError(f"entries {seen[key]} and {e['id']} name the same live path")


def check_not_public_entry(ctx: Ctx, e: dict, kind: str, live: Path) -> None:
    """A private entry must not write into a file that a public entry publishes (compared by real path, so a junction
    or symlink in a configured path cannot hide the overlap)."""
    rl = real(live)
    for pe in ctx.manifest["entries"]:
        if entry_store(pe) == "public":
            plive, _ = live_location(ctx, pe)
            rp = real(plive)
            if rl == rp or (kind == "dir" and is_within(rp, rl)):
                raise EntryError(f"{e['id']}: live path lies where public entry {pe['id']} publishes; refused")


def resolve_entry(ctx: Ctx, e: dict) -> Entry:
    live, live_root = live_location(ctx, e)
    safe_path(e["live"], live, live_root, f"{e['id']}: live path")
    kind = e.get("kind", "file")
    if kind == "file" and deny_listed(live.name):
        raise EntryError(f"{e['id']}: {live.name} is on the deny list")
    if entry_store(e) == "public":
        prefix = public_template(ctx, e, live, live_root)
        tpl = ctx.root / prefix
        safe_path(prefix, tpl, ctx.root, f"{e['id']}: template path")
    else:
        prefix = f"files/{e['id']}"
        tpl = ctx.store / prefix
        safe_path(e["id"], tpl, ctx.store, f"{e['id']}: template path")
        check_live_not_public(ctx, e["id"], kind, live)
        check_not_public_entry(ctx, e, kind, live)
    return Entry(e["id"], kind, live, tpl, tuple(e.get("include", ["*"])), prefix, entry_store(e) == "public")


def overlaps_public(rel: str, kind: str, patterns) -> bool:
    """Would a file at rel (or, for a directory, any member of it) be selected by public_auto?"""
    segs = rel.split("/")
    if kind == "file":
        return match_public(rel, patterns)
    return any(len(p.split("/")) == len(segs) + 1 and all(fnmatch.fnmatch(s, g) for s, g in zip(segs, p.split("/")))
               for p in patterns)


def check_live_not_public(ctx: Ctx, eid: str, kind: str, live: Path) -> None:
    """A live path inside the public tree must be ignored by the public repository and outside public_auto;
    otherwise a private template could be rendered into a file the hooks publish (configuration error)."""
    # by resolved real path: a junction or link in the configured path (CLAUDE_CONFIG_DIR may be one) can lead
    # into the public tree although the path does not look like it
    live, root = Path(os.path.realpath(live)), Path(os.path.realpath(ctx.root))
    if not is_within(live, root):
        return
    rel = os.path.relpath(live, root).replace(os.sep, "/")
    if rel == "." or overlaps_public(rel, kind, ctx.manifest["public_auto"]):
        raise EnvError(f"entry {eid}: live path lies in the public tree and matches public_auto; refused")
    if not git_ignored(ctx.root, rel if kind == "file" else rel + "/x"):
        raise EnvError(f"entry {eid}: live path lies in the public tree and is not ignored by it; refused")


def list_dir(path: Path, include, missing_ok: bool, what: str) -> set[str]:
    """Flat member names. A missing or unreadable directory is an error, never a set of deletions."""
    try:
        items = list(os.scandir(path))
    except FileNotFoundError:
        if missing_ok:
            return set()
        raise EntryError(f"{what}: directory is missing; nothing deleted") from None
    except OSError as e:
        raise EntryError(f"{what}: directory unreadable ({e.strerror or e.__class__.__name__}); nothing deleted") from None
    names = set()
    for it in items:
        if not match_include(it.name, include) or deny_listed(it.name):
            continue
        if is_reparse(it.path):
            raise EntryError(f"{what}: member {it.name} is a symlink, junction or reparse point")
        if it.is_file(follow_symlinks=False):
            names.add(it.name)
    return names


def entry_members(ent: Entry, state: dict) -> list[str]:
    known = bool(state["entries"].get(ent.id))   # a missing live side is only fine before the first sync
    if ent.kind == "file":
        if known and not ent.live.parent.exists():
            raise EntryError(f"{ent.id}: live directory is missing; nothing deleted")
        if known and not ent.tpl.is_dir():
            raise EntryError(f"{ent.id}: template directory is missing; nothing deleted")
        return [ent.live.name]
    return sorted(list_dir(ent.live, ent.include, not known, f"{ent.id}: live")
                  | list_dir(ent.tpl, ent.include, not known, f"{ent.id}: template"))


def live_path(ent: Entry, name: str) -> Path:
    return ent.live if ent.kind == "file" else ent.live / name


# --- sync state and reconciliation (design: Sync state and the reconciliation rule) -------------
def load_state(ctx: Ctx) -> dict:
    p = ctx.envdir / "state.json"
    try:
        data = json.loads(p.read_text("utf-8"))
        if isinstance(data.get("entries"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"entries": {}}


def save_state(ctx: Ctx, state: dict) -> None:
    write_atomic(ctx.envdir / "state.json", json.dumps(state, indent=1, sort_keys=True).encode())


def get_base(state: dict, eid: str, name: str) -> dict | None:
    return state["entries"].get(eid, {}).get(name)


def set_base(state: dict, eid: str, name: str, repo_h, live_h) -> None:
    members = state["entries"].setdefault(eid, {})
    if repo_h is None and live_h is None:
        members.pop(name, None)
    else:
        members[name] = {"repo": repo_h, "live": live_h}
    if not members:
        state["entries"].pop(eid, None)


def decide(repo_h, live_h, base) -> str:
    """The table in the design. Hashes are of the rendered template and of the live bytes; None = absent."""
    if base is None:
        if repo_h == live_h:
            return "none" if repo_h is None else "record"
        if repo_h is None:
            return "capture"
        return "apply" if live_h is None else "conflict"
    repo_changed, live_changed = repo_h != base["repo"], live_h != base["live"]
    if not repo_changed and not live_changed:
        return "none"
    if not repo_changed:
        return "capture"
    if not live_changed:
        return "apply"
    return "record" if repo_h == live_h else "conflict"


class Result(NamedTuple):
    entry: str
    member: str
    action: str       # capture apply conflict error skip needs-apply needs-capture none record
    detail: str = ""


class Plan(NamedTuple):
    name: str
    action: str
    repo_h: str | None
    live_h: str | None
    rendered: bytes | None
    live_b: bytes | None


def decode(data: bytes, what: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise EntryError(f"{what}: not UTF-8 text") from None


def plan_member(ctx: Ctx, ent: Entry, name: str, state: dict, mode: str, force: str | None) -> Plan:
    live_b = read_bytes(live_path(ent, name))
    tpl_b = read_bytes(ent.tpl / name)
    rendered = None if tpl_b is None else render(decode(tpl_b, name), entry_vars(ctx, ent)).encode("utf-8")
    repo_h, live_h = sha(rendered), sha(live_b)
    action = decide(repo_h, live_h, get_base(state, ent.id, name))
    if force and repo_h != live_h:
        action = force
    if action in ("capture", "apply") and mode in ("capture", "apply") and action != mode:
        action = "needs-" + action          # the other direction is reported, not touched
    return Plan(name, action, repo_h, live_h, rendered, live_b)


def write_conflict(ctx: Ctx, ent: Entry, p: Plan) -> str:
    d = ctx.envdir / "conflicts" / ent.id
    mkdir_for(d)
    paths = []
    for suffix, data in ((".repo", p.rendered), (".live", p.live_b)):
        if data is None:
            paths.append("absent")
        else:
            mkdir_for((d / (p.name + suffix)).parent)           # a member name may hold sub-directories
            write_private(d / (p.name + suffix), data)
            paths.append(str(d / (p.name + suffix)))
    return "|".join(paths)


def validate(name: str, data: bytes) -> None:
    low = name.lower()
    try:
        if low.endswith(".json"):
            json.loads(data.decode("utf-8"))
        elif low.endswith(".toml"):
            tomllib.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise EntryError(f"{name}: rendered result is not valid ({e}); live file untouched") from None


def swap_live(ctx: Ctx, ent: Entry, name: str, data: bytes | None, expect_h) -> bool:
    """Replace (or delete when data is None) a live member. False = the live file changed since the decision."""
    path = live_path(ent, name)
    link_error = EntryError(f"{name}: the live file is a symlink or reparse point; refused")
    if is_reparse(path):
        raise link_error
    tmp = None
    if data is not None:
        validate(name, data)
        tmp = make_tmp(path, data)
        if ctx.after_tmp:
            ctx.after_tmp(path)
    if is_reparse(path):                     # the target became a link while we prepared the write
        if tmp:
            tmp.unlink(missing_ok=True)
        raise link_error
    cur = read_bytes(path)
    if sha(cur) != expect_h:
        if tmp:
            tmp.unlink(missing_ok=True)
        return False
    try:
        if cur is not None:      # back up exactly the bytes that are about to be replaced
            b = ctx.envdir / "backups" / ctx.stamp / ent.id / name
            mkdir_for(b.parent)
            write_private(b, cur)
        if tmp:
            os.replace(tmp, path)
        else:
            path.unlink()
    except OSError as e:
        if tmp:
            tmp.unlink(missing_ok=True)
        raise EntryError(f"{name}: cannot replace live file ({e.strerror or e.__class__.__name__})") from None
    return True


def prune_backups(ctx: Ctx, keep: int = BACKUPS_KEPT) -> None:
    base = ctx.envdir / "backups"
    if base.is_dir():
        for old in sorted(p for p in base.iterdir() if p.is_dir())[:-keep]:
            shutil.rmtree(old, ignore_errors=True)


def do_action(ctx: Ctx, ent: Entry, p: Plan, state: dict) -> bool:
    """Execute capture or apply for one member. False = restart (live changed under us)."""
    tpl = ent.tpl / p.name
    if p.action == "capture":
        data = None if p.live_b is None else capture_text(decode(p.live_b, p.name), entry_vars(ctx, ent)).encode("utf-8")
        if data is None:
            tpl.unlink(missing_ok=True)
        else:
            write_atomic(tpl, data)
        ctx.captured[f"{ent.prefix}/{p.name}"] = sha(data)
        set_base(state, ent.id, p.name, p.live_h, p.live_h)
    elif p.action == "apply":
        if not swap_live(ctx, ent, p.name, p.rendered, p.live_h):
            return False
        set_base(state, ent.id, p.name, p.repo_h, p.repo_h)
    elif p.action == "record":
        set_base(state, ent.id, p.name, p.repo_h, p.live_h)
    return True


def execute_member(ctx, ent, p: Plan, state, mode, force, dry) -> Result:
    for _ in range(3):                      # first try plus at most two restarts
        if p.action == "conflict":
            return Result(ent.id, p.name, "conflict", "dry" if dry else write_conflict(ctx, ent, p))
        gone = (p.action == "capture" and p.live_b is None) or (p.action == "apply" and p.rendered is None)
        detail = "deleted" if gone else ""
        if dry or p.action in ("none", "needs-apply", "needs-capture"):
            return Result(ent.id, p.name, p.action, detail)
        if do_action(ctx, ent, p, state):
            return Result(ent.id, p.name, p.action, detail)
        p = plan_member(ctx, ent, p.name, state, mode, force)
    return Result(ent.id, p.name, "error", "live file kept changing while writing; run again")


def private_in_live(ctx: Ctx, ent: Entry, members: list[str]) -> str | None:
    """The first live member of a public entry that holds a [private] value (None = clean). Nothing of the value, not
    even the variable's name, is reported."""
    pm = private_matcher(ctx, only_private=True)
    for name in members if pm else []:
        data = read_bytes(live_path(ent, name))
        if data is not None and pm[0].search(data.decode("utf-8", "replace")):
            return name
    return None


def reconcile_entry(ctx, ent, mode, force, state, dry) -> list[Result]:
    members = entry_members(ent, state)
    hit = private_in_live(ctx, ent, members) if ent.public else None
    if hit:                                           # a public template may carry no trace of a private value
        return [Result(ent.id, hit, "refused", f"{hit} holds a [private] value; the entry is stopped, nothing written")]
    plans = [plan_member(ctx, ent, n, state, mode, force) for n in members]
    if any(p.action == "conflict" for p in plans):    # a conflict stops the whole entry
        return [execute_member(ctx, ent, p, state, mode, force, dry) if p.action == "conflict"
                else Result(ent.id, p.name, "none") for p in plans]
    return [execute_member(ctx, ent, p, state, mode, force, dry) for p in plans]


def reconcile_all(ctx: Ctx, mode: str = "sync", ids=None, force: str | None = None, dry: bool = False,
                  which: str | None = None) -> list[Result]:
    """`which` limits the run to the public or the private entries (the cycles); public entries need no store."""
    entries = ctx.manifest["entries"]
    if ids is not None:
        unknown = [i for i in ids if i not in {e["id"] for e in entries}]
        if unknown:
            raise EnvError(f"unknown entry id: {', '.join(unknown)}")
        entries = [e for e in entries if e["id"] in ids]
    if which:
        entries = [e for e in entries if entry_store(e) == which]
    results: list[Result] = []
    skip = None
    if ctx.store is None:
        skip = "no private store configured (local.toml private_store); entries skipped"
    elif not ctx.store.is_dir():
        skip = "private store directory not found; run tools/bootstrap.py"
    if skip and any(entry_store(e) == "private" for e in entries):
        results.append(Result("-", "-", "skip", skip))
        entries = [e for e in entries if entry_store(e) == "public"]
    if not entries:
        return results
    if mode != "apply":
        check_collisions(ctx.vars)
    state = load_state(ctx)
    before = json.dumps(state, sort_keys=True)
    resolved: list[Entry] = []
    for e in entries:                        # resolve every entry first: a configuration error aborts before any write
        try:
            resolved.append(resolve_entry(ctx, e))
        except EntryError as ex:
            results.append(Result(e["id"], "", "error", str(ex)))
    for ent in resolved:
        try:
            results += reconcile_entry(ctx, ent, mode, force, state, dry)
        except EntryError as ex:
            results.append(Result(ent.id, "", "error", str(ex)))
    if not dry:
        if json.dumps(state, sort_keys=True) != before:
            save_state(ctx, state)
        prune_backups(ctx)
        add_pending(ctx, ctx.captured)
        ctx.captured = {}
    return results


def read_pending(ctx: Ctx) -> dict:
    """Template members written or deleted by a capture and not yet committed, with the hash of the bytes the
    capture wrote (None = deleted). Only these, and only while the file still matches, are ever staged."""
    try:
        data = json.loads((ctx.envdir / "pending.json").read_text("utf-8"))
        return {p: h for p, h in data.items() if (h is None or isinstance(h, str))
                and (p.startswith("workspace/") or (p.startswith("files/") and p.count("/") >= 2))}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def write_pending(ctx: Ctx, pending: dict) -> None:
    write_atomic(ctx.envdir / "pending.json", json.dumps(pending, indent=1, sort_keys=True).encode())


def add_pending(ctx: Ctx, items: dict) -> None:
    if items:
        write_pending(ctx, {**read_pending(ctx), **items})


def format_results(results: list[Result], dry: bool = False) -> list[str]:
    groups: dict[tuple[str, str], list[Result]] = {}
    for r in results:
        if r.action not in ("none", "record"):
            groups.setdefault((r.entry, r.action), []).append(r)
    lines = []
    for (eid, action), rs in groups.items():
        names = ", ".join(r.member + (" [deleted]" if r.detail == "deleted" else "") for r in rs)
        if action in ("capture", "apply"):
            verb = f"would {action}" if dry else {"capture": "captured", "apply": "applied"}[action]
            lines.append(f"envsync: {verb} {eid} ({names})")
        elif action == "conflict":
            parts = []
            for r in rs:
                repo_p, _, live_p = r.detail.partition("|") if r.detail != "dry" else ("-", "", "-")
                parts.append(f"{r.member}: repo={repo_p} live={live_p}")
            lines.append(f"envsync: CONFLICT {eid}: {'; '.join(parts)}; keep live: envsync capture --force {eid}; "
                         f"keep repo: envsync apply --force {eid}")
        elif action == "error":
            lines.append(f"envsync: ERROR {eid}: {rs[0].detail}")
        elif action == "refused":
            lines.append(f"envsync: REFUSED {eid}: {rs[0].detail}")
        elif action == "skip":
            lines.append(f"envsync: {rs[0].detail}")
        else:
            other = action.split("-", 1)[1]
            lines.append(f"envsync: {eid} needs {other} ({names}); run: envsync {other} {eid}")
    return lines


# --- guard (design: Guard) ----------------------------------------------------------------------
class Finding(NamedTuple):
    where: str
    line: int
    kind: str
    detail: str


ASSIGN_RE = re.compile(r"""(?ix)(?:key|token|secret|passw(?:or)?d)["']?\s*[:=]\s*
    (?:"([^"\s]{16,})"|'([^'\s]{16,})'|([A-Za-z0-9_+/=.-]{16,}))""")
TOKEN_RES = [
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}")),
    ("github-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("slack-token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
_TAIL = r"[^\s\"'`<>|*?,;)]*"
# No exemptions: every match is a finding, and documentation describes path shapes in words.
PATH_RES = [
    ("local-path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]" + _TAIL)),                       # drive letter
    ("local-path", re.compile(r"(?<![A-Za-z0-9_.-])/(?:mnt/)?[A-Za-z]/Users(?![A-Za-z0-9_.-])(?:/" + _TAIL + ")?")),
    ("local-path", re.compile(r"(?<![A-Za-z0-9_.-])/(?:home|Users)/[A-Za-z0-9._-]+(?:/" + _TAIL + ")?")),
    ("local-path", re.compile(r"(?<![\\A-Za-z0-9_.-])\\\\[A-Za-z0-9._$-]+\\[A-Za-z0-9._$-]+(?:\\" + _TAIL + ")?")),  # UNC
    # the same share with every backslash doubled, as in a JSON string (a settings file)
    ("local-path", re.compile(r"(?<![\\A-Za-z0-9_.-])\\\\\\\\[A-Za-z0-9._$-]+\\\\[A-Za-z0-9._$-]+(?:\\\\" + _TAIL + ")?")),
]
TRAILER_RE = re.compile(r"^[A-Za-z][A-Za-z-]*:\s")
IDENT_OK = re.compile(r"[^@\s<>]+@users\.noreply\.github\.com|noreply@[^@\s<>]+", re.I)


def identity_ok(email: str) -> bool:
    return bool(IDENT_OK.fullmatch(email))


def private_matcher(ctx: Ctx, only_private: bool = False):
    """Regex and name lookup for every [private] value and every path-like variable value, in every spelling
    (only the [private] values when only_private)."""
    lookup: dict[str, str] = {}
    pieces: dict[str, str] = {}
    for name, val in ctx.vars.items():
        pathlike = bool(re.search(r"[\\/]", val) or re.match(r"[A-Za-z]:", val)) and not only_private
        # a [private] value of any length counts; only path-like values keep the minimum length
        if not val or not (name in ctx.private or (pathlike and len(val) >= MIN_VALUE_LEN)):
            continue
        for text in spellings(val).values():
            key = text.lower()
            if key not in lookup:
                lookup[key] = name
                # a short value would match inside words: it must stand alone
                esc = re.escape(text)
                pieces[key] = esc if len(text) >= MIN_VALUE_LEN else r"(?<![A-Za-z0-9_])" + esc + r"(?![A-Za-z0-9_])"
    if not lookup:
        return None
    rx = re.compile("|".join(pieces[k] for k in sorted(lookup, key=len, reverse=True)), re.I)
    return rx, lookup


def scan_text(text: str, where: str, mode: str = "public", pm=None, message: bool = False) -> list[Finding]:
    out: list[Finding] = []
    for n, line in enumerate(text.splitlines(), 1):
        def hit(kind, m, n=n):
            out.append(Finding(where, n, kind, mask(m.group(0))))
        for kind, rx in TOKEN_RES:
            for m in rx.finditer(line):
                hit(kind, m)
        for m in ASSIGN_RE.finditer(line):
            val = next(g for g in m.groups() if g)
            if val[0] not in "$<{%" and (m.group(3) is None or re.search(r"\d", val)):
                hit("secret-assignment", m)
        for m in EMAIL_RE.finditer(line):
            if message and TRAILER_RE.match(line) and identity_ok(m.group(0)):
                continue
            hit("email", m)
        if mode == "public":
            for kind, rx in PATH_RES:
                for m in rx.finditer(line):
                    hit(kind, m)
            if pm:                    # [private] values are single-line (refused at load), so a line scan is complete
                for m in pm[0].finditer(line):
                    out.append(Finding(where, n, f"private value {pm[1][m.group(0).lower()]}", ""))
    return out


def make_scanner(ctx: Ctx, mode: str, generic: bool):
    pm = None if (generic or mode == "private") else private_matcher(ctx)
    scan = lambda text, where, message=False: scan_text(text, where, mode, pm, message)  # noqa: E731
    scan.strict = mode == "public"        # a public path must be UTF-8 text: anything else cannot be scanned, so refuse
    return scan


def scan_content(data: bytes, where: str, scan) -> list[Finding]:
    """Scan one blob. Public mode: it must decode as UTF-8 without NUL (UTF-16, binary and invalid text are findings,
    never skipped). Private mode keeps the lenient rule: binary data is skipped, other bytes decode with replacement."""
    if getattr(scan, "strict", False):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return [Finding(where, 0, "non-text", "not valid UTF-8")]
        return [Finding(where, 0, "non-text", "NUL byte")] if "\0" in text else scan(text, where)
    return [] if b"\0" in data[:8192] else scan(data.decode("utf-8", "replace"), where)


def scan_file(data: bytes, name: str, scan) -> list[Finding]:
    return scan(name, f"file name {name}") + scan_content(data, name, scan)


def guard_paths(root: Path, paths, scan) -> list[Finding]:
    out = []
    for p in paths:
        data = Path(p).read_bytes()
        name = os.path.relpath(p, root).replace(os.sep, "/") if is_within(p, root) else os.path.basename(p)
        out += scan_file(data, name, scan)
    return out


def guard_staged(repo: Path, scan) -> list[Finding]:
    raw = git(repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR").stdout.decode("utf-8", "replace")
    out = []
    for name in filter(None, raw.split("\0")):
        out += scan_file(git(repo, "show", f":{name}").stdout, name, scan)
    return out


def guard_all(repo: Path, scan) -> list[Finding]:
    raw = git(repo, "ls-files", "-z").stdout.decode("utf-8", "replace")
    out = []
    for name in filter(None, raw.split("\0")):
        try:
            out += scan_file((repo / name).read_bytes(), name, scan)
        except OSError:
            pass
    return out


def log_commits(repo: Path, rng: str, *extra: str) -> list[dict]:
    fmt = "--format=%x01%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%B%x1e"
    raw = git(repo, "log", "--reverse", fmt, rng, *extra).stdout.decode("utf-8", "replace")
    commits = []
    for rec in raw.split("\x01")[1:]:
        head = rec.partition("\x1e")[0]
        sha_, an, ae, cn, ce, msg = head.split("\x1f", 5)
        commits.append({"sha": sha_, "an": an, "ae": ae, "cn": cn, "ce": ce, "msg": msg.strip()})
    return commits


def changed_paths(repo: Path, sha_: str) -> list[str]:
    """Paths a commit changes (a merge: against each parent; a root commit: every file), no patch parsing."""
    raw = git(repo, "diff-tree", "-r", "-m", "--root", "--no-commit-id", "--name-only", "-z", sha_).stdout
    return list(dict.fromkeys(n for n in raw.decode("utf-8", "replace").split("\0") if n))


def guard_tags(repo: Path, rng: str, scan) -> list[Finding]:
    """A pushed ref may be an annotated tag (push.followTags): scan the tag object's name, message and tagger,
    following a tag of a tag."""
    obj, out = rng.rpartition("..")[2], []
    for _ in range(5):
        if git(repo, "cat-file", "-t", obj, check=False).stdout.strip() != b"tag":
            break
        head, _, msg = git(repo, "cat-file", "tag", obj).stdout.decode("utf-8", "replace").partition("\n\n")
        where, nxt = f"tag {obj[:8]}", None
        for line in head.splitlines():
            m = re.match(r"tagger (.*?) <([^>]*)>", line)
            if m:
                out += scan(m.group(1), f"{where} identity")
                if not identity_ok(m.group(2)):
                    out.append(Finding(where, 0, "identity", mask(m.group(2))))
            elif line.startswith("tag "):
                out += scan(line[4:], f"{where} name")
            elif line.startswith("object "):
                nxt = line[7:]
        out += scan(msg, f"{where} message", True)
        if not nxt:
            break
        obj = nxt
    return out


def guard_range(repo: Path, rng: str, scan, new_ref: bool = False) -> list[Finding]:
    """Every outgoing commit: the full content of each blob it changes, the file names, the message and the
    author and committer identities; and the tag object when the range ends in an annotated tag.
    new_ref: a new remote ref; commits already on a remote ref are already published and are skipped."""
    out = guard_tags(repo, rng, scan)
    for c in log_commits(repo, rng, *(("--not", "--remotes") if new_ref else ())):
        where = f"commit {c['sha'][:8]}"
        out += scan(c["msg"], f"{where} message", True)
        for email in (c["ae"], c["ce"]):
            if not identity_ok(email):
                out.append(Finding(where, 0, "identity", mask(email)))
        for person in (c["an"], c["cn"]):
            out += scan(person, f"{where} identity")
        for path in changed_paths(repo, c["sha"]):
            out += scan(path, f"{where} file name")
            blob = git(repo, "cat-file", "blob", f"{c['sha']}:{path}", check=False)
            if blob.returncode == 0:                                         # a deleted file or a submodule has no blob
                out += scan_content(blob.stdout, f"{where}:{path}", scan)
    return list(dict.fromkeys(out))                 # a merge appears once per parent: report each finding once


def guard_message(text: str, scan) -> list[Finding]:
    body = "\n".join(l for l in text.splitlines() if not l.startswith("#"))
    return scan(body, "commit message", True)


def check_identity_now(repo: Path) -> str | None:
    """Reason when the identity git would use for a commit in repo is refused by the guard (or None)."""
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        r = git(repo, "var", var, check=False)
        m = re.search(r"<([^>]*)>", r.stdout.decode("utf-8", "replace"))
        if r.returncode or not m:
            return "no usable git identity (set user.name and user.email)"
        if not identity_ok(m.group(1)):
            return "git identity is not a noreply address (use <id>+<name>@users.noreply.github.com)"
    return None


def norm_url(url: str) -> str:
    u = url.strip().lower()
    u = re.sub(r"^[a-z+]+://", "", u)
    u = re.sub(r"^[^@/]*@", "", u)
    u = u.replace(":", "/", 1) if re.match(r"^[^/]+:[^/]", u) else u
    return re.sub(r"(\.git)?/*$", "", u)


def default_gh(args: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return p.returncode, p.stdout


def push_urls(repo: Path, remote: str) -> list[str]:
    """Every push URL of the remote (git pushes to all of them when several are configured)."""
    r = git(repo, "remote", "get-url", "--push", "--all", remote, check=False)
    return [l.strip() for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]


def public_remote_url(ctx: Ctx) -> str:
    """The public repository's push URL: local.toml public_remote, else the one recorded on first use."""
    if ctx.local.get("public_remote"):
        return ctx.local["public_remote"]
    rec = ctx.envdir / "public_remote"
    try:
        text = rec.read_text("utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    up = upstream(ctx.root)
    urls = push_urls(ctx.root, up[0] if up else "origin")
    if len(urls) != 1:
        raise EnvError("the public repository needs exactly one push URL to record as its public remote")
    write_atomic(rec, urls[0].encode("utf-8"))
    return urls[0]


def destination_problem(ctx: Ctx, which: str, urls: list[str]) -> str | None:
    """Why a push to these URLs is refused: exactly one URL, equal to the one this repository may use."""
    if len(urls) != 1:
        return f"{len(urls)} push URLs are configured; exactly one is required"
    public = public_remote_url(ctx)
    if which == "public":
        return None if norm_url(urls[0]) == norm_url(public) else "push URL differs from the recorded public remote"
    want = ctx.local.get("remote") or ""
    if not want or norm_url(urls[0]) != norm_url(want):
        return "push URL differs from private_remote in local.toml"
    if norm_url(urls[0]) == norm_url(public):
        return "private store pushes to the public remote"
    return None


def push_target(ctx: Ctx, which: str, repo: Path, remote: str) -> tuple[str | None, str]:
    """(URL to push to, "ok") or (None, reason). The private store is also checked for visibility PRIVATE on every
    push (no cache)."""
    urls = push_urls(repo, remote)
    why = destination_problem(ctx, which, urls)
    if not why and which == "private":
        why = visibility_problem(ctx, urls[0])
    return (None, why) if why else (urls[0], "ok")


def visibility_problem(ctx: Ctx, url: str) -> str | None:
    """The private store may only receive pushes while its remote is PRIVATE (checked on every push, no cache)."""
    rc, out = ctx.run_gh(["repo", "view", url, "--json", "visibility"])
    try:
        vis = str(json.loads(out).get("visibility", "")).upper() if rc == 0 else ""
    except (ValueError, AttributeError):
        vis = ""
    return None if vis == "PRIVATE" else f"remote visibility is {vis or 'unknown'}, not PRIVATE"


# --- git plumbing -------------------------------------------------------------------------------
def git(repo, *args, env=None, check=True, timeout=None, input=None) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_PREFIX")}
    e.update(GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1")
    e.update(env or {})  # a caller may override a default (check-ignore refuses literal pathspecs)
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=off", "-C", str(repo), *args],
                           capture_output=True, env=e, timeout=timeout, input=input)
    except OSError as ex:
        raise GitError(f"git unavailable: {ex}") from None
    if check and p.returncode:
        raise GitError(f"git {args[0]} failed: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p


def gout(repo, *args, **kw) -> str:
    return git(repo, *args, **kw).stdout.decode("utf-8", "replace").rstrip("\n")


def rev_parse(repo, rev: str) -> str | None:
    r = git(repo, "rev-parse", "--verify", "--quiet", rev + "^{commit}", check=False)
    return r.stdout.decode().strip() if r.returncode == 0 else None


def upstream(repo) -> tuple[str, str] | None:
    """(remote name, remote branch ref) of the current branch, or None."""
    branch = git(repo, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.decode().strip()
    if not branch:
        return None
    cfg = lambda k: git(repo, "config", "--get", f"branch.{branch}.{k}", check=False).stdout.decode().strip()
    remote, merge = cfg("remote"), cfg("merge")
    return (remote, merge) if remote and merge else None


def outgoing_count(repo) -> int:
    r = git(repo, "rev-list", "--count", "@{u}..HEAD", check=False)
    return int(r.stdout.decode().strip() or 0) if r.returncode == 0 else 0


def fetch_ff(repo) -> tuple[str, str]:
    """Fetch, then fast-forward when no commit is unpushed. Returns (state, note); state: ok | diverged | blocked."""
    up = upstream(repo)
    if up is None:
        return "ok", ""
    try:
        git(repo, "fetch", "--quiet", up[0], timeout=FETCH_TIMEOUT, check=False)    # offline is fine
    except subprocess.TimeoutExpired:
        pass
    head, tip = rev_parse(repo, "HEAD"), rev_parse(repo, "@{u}")
    if not head or not tip or head == tip:
        return "ok", ""
    anc = lambda a, b: git(repo, "merge-base", "--is-ancestor", a, b, check=False).returncode == 0
    if anc(tip, head):
        return "ok", ""                       # only ahead: unpushed commits, nothing to fast-forward
    if anc(head, tip):
        # git overwrites ignored files and refuses only untracked ones: never let it touch a local file that the
        # incoming commits would add (it may hold the only copy of someone's notes)
        added = git(repo, "diff", "--name-only", "--diff-filter=A", "--no-renames", "-z", head, tip).stdout
        clash = [n for n in added.decode("utf-8", "replace").split("\0") if n and os.path.lexists(repo / n)]
        if clash:
            return "blocked", ("incoming commits would overwrite local untracked or ignored files "
                               f"({', '.join(clash[:3])}); move them away, then run again")
        r = git(repo, "merge", "--ff-only", "--quiet", "@{u}", check=False)
        if r.returncode:
            return "blocked", "cannot fast-forward (local changes in the way): " + r.stderr.decode("utf-8", "replace").strip()[:200]
        return "ok", ""
    return "diverged", "local and remote both advanced; no rebase or merge was tried"


def stage(repo, env, paths: list[str]) -> None:
    for i in range(0, len(paths), 50):
        git(repo, "add", "-A", "--", *paths[i:i + 50], env=env)


def tree_entries(repo, rev, names: list[str], env=None) -> dict:
    out = {}
    if not rev or not names:
        return out
    raw = git(repo, "ls-tree", "-r", "-z", rev, "--", *names, env=env).stdout.decode("utf-8", "replace")
    for rec in filter(None, raw.split("\0")):
        meta, _, name = rec.partition("\t")
        mode, _, sha_ = meta.split(" ")
        out[name] = (mode, sha_)
    return out


def sync_main_index(repo, old: str | None, new: str, names: list[str]) -> list[str]:
    """Bring the ordinary index in step for the hook's paths; hand-staged differences are left and reported."""
    cur = {}
    raw = git(repo, "ls-files", "-s", "-z", "--", *names).stdout.decode("utf-8", "replace")
    for rec in filter(None, raw.split("\0")):
        meta, _, name = rec.partition("\t")
        mode, sha_, _stage = meta.split(" ")
        cur[name] = (mode, sha_)
    olde, newe = tree_entries(repo, old, names), tree_entries(repo, new, names)
    lines, notes = [], []
    for n in names:
        if cur.get(n) != olde.get(n):
            notes.append(f"envsync: {n} has other staged changes; left as is")
        elif newe.get(n):
            lines.append("%s %s\t%s\n" % (*newe[n], n))
        elif n in cur:
            lines.append("0 %s\t%s\n" % ("0" * len(cur[n][1]), n))
    if lines:
        git(repo, "update-index", "--index-info", input="".join(lines).encode("utf-8"))
    return notes


# --- sync cycle (design: Hooks, The cycle) ------------------------------------------------------
class Scope(NamedTuple):
    entries: frozenset | None = None     # None = every entry
    public: tuple | None = None          # None = every public_auto path


def expand_public(ctx: Ctx, only: tuple | None) -> list[str]:
    """Existing or tracked files under public_auto (or the given files); unsafe paths are skipped."""
    pats = ctx.manifest["public_auto"]
    found: set[str] = set()
    if only is None:
        for pat in pats:
            found |= {p.relative_to(ctx.root).as_posix() for p in ctx.root.glob(pat)}
        tracked = git(ctx.root, "ls-files", "-z").stdout.decode("utf-8", "replace").split("\0")
        found |= {t for t in tracked if t and match_public(t, pats)}
    else:
        found = {f for f in only if match_public(f, pats)}
    ok = []
    for rel in sorted(found):
        p = ctx.root / rel
        if deny_listed(p.name) or reparse_in_chain(p, ctx.root) or p.is_dir():
            continue
        ok.append(rel)
    return ok


@contextmanager
def file_lock(path: Path, timeout: float):
    """OS-held lock: released by the OS when the process ends, so a slow cycle never loses it to a timeout."""
    mkdir_for(path.parent)
    f = open(path, "a+b")
    got, deadline = False, time.monotonic() + timeout
    while True:
        try:
            f.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            got = True
            break
        except OSError:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)
    try:
        yield got
    finally:
        if got:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()


def op_in_progress(repo: Path) -> str | None:
    """A merge, rebase, cherry-pick or revert started by hand: the cycle must not commit into it."""
    gd = Path(gout(repo, "rev-parse", "--absolute-git-dir"))
    # the markers git's own shell prompt (git-prompt.sh) reads; BISECT_LOG is no commit risk. `sequencer` is a
    # multi-commit cherry-pick or revert (paused between commits, possibly with no CHERRY_PICK_HEAD yet).
    for marker, label in (("MERGE_HEAD", "merge"), ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert"),
                          ("sequencer", "cherry-pick or revert sequence"), ("rebase-merge", "rebase"),
                          ("rebase-apply", "rebase")):
        if (gd / marker).exists():
            return label
    return None


def commit_paths(ctx: Ctx, which: str, repo: Path, paths: list[str], event: str, scan) -> tuple[list[str], bool]:
    """Commit exactly `paths` through an isolated index; guard first; then sync the ordinary index.
    Returns (report lines, done): done is False when the commit was refused and the paths must be retried."""
    idx = ctx.envdir / f"index-{which}"
    env = {"GIT_INDEX_FILE": str(idx)}
    busy = op_in_progress(repo)
    if busy:
        return [f"envsync: {which}: a {busy} is in progress; nothing committed"], False
    old = rev_parse(repo, "HEAD")
    paths = [p for p in paths if (repo / p).exists() or (old and tree_entries(repo, old, [p]))]
    if not paths:
        return [], True
    mkdir_for(ctx.envdir)
    idx.unlink(missing_ok=True)
    try:
        if old:
            git(repo, "read-tree", "HEAD", env=env)
        stage(repo, env, paths)
        names = [n for n in git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", env=env)
                 .stdout.decode("utf-8", "replace").split("\0") if n]
        if not names:
            return [], True
        denied = [n for n in names if deny_listed(os.path.basename(n))]
        if denied:
            return [f"envsync: {which}: deny-listed path staged ({', '.join(denied[:3])}); nothing committed"], True
        found = []
        for n in names:
            found += scan(n, f"file name {n}")
            found += scan_blob_staged(repo, env, n, scan)
        if found:
            return ["envsync: guard blocked the commit: "
                    + "; ".join(f"{f.where}:{f.line} {f.kind}" for f in found[:5])], False
        why = check_identity_now(repo)
        if why:
            return [f"envsync: {which}: not committed: {why}"], False
        ids = sorted({n.split("/")[1] if n.startswith("files/") and n.count("/") >= 2 else os.path.basename(n)
                      for n in names})
        git(repo, "commit", "--quiet", "-m", f"{AUTO_PREFIX}{event} {' '.join(ids)}", "-m", AUTO_TRAILER, env=env)
        new = rev_parse(repo, "HEAD")
        notes = sync_main_index(repo, old, new, names)
        return [f"envsync: committed {which} ({' '.join(ids)})"] + notes, True
    finally:
        idx.unlink(missing_ok=True)


def scan_blob_staged(repo, env, name, scan) -> list[Finding]:
    return scan_content(git(repo, "show", f":{name}", env=env, check=False).stdout, name, scan)


def record_last_push(ctx: Ctx, which: str, ok: bool, message: str) -> None:
    p = ctx.envdir / "last_push.json"
    try:
        data = json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    data[which] = {"ok": ok, "message": message, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_atomic(p, json.dumps(data, indent=1).encode())


def read_last_push(ctx: Ctx) -> dict:
    try:
        return json.loads((ctx.envdir / "last_push.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def repo_of(ctx: Ctx, which: str) -> Path | None:
    return ctx.root if which == "public" else ctx.store


def push_repo(ctx: Ctx, which: str) -> tuple[bool, str]:
    """Push only envsync commits, guarded, fast-forward only; the result goes to last_push.json."""
    repo = repo_of(ctx, which)
    up = upstream(repo) if repo else None
    if up is None:
        return False, "no upstream configured"
    tip = rev_parse(repo, "HEAD")                  # fixed now: the range, the guard and the push all use this commit
    tracking = f"refs/remotes/{up[0]}/{up[1].removeprefix('refs/heads/')}"       # this branch's ref, pinned before the push
    commits = log_commits(repo, f"{tracking}..{tip}") if tip else []
    if not commits:
        return True, "nothing to push"
    try:
        if which == "private":
            check_store_separate(ctx)
        ok, msg = _push_checked(ctx, which, repo, up, commits, tip, tracking)
    except EnvError as e:
        ok, msg = False, str(e)
    record_last_push(ctx, which, ok, msg)
    return ok, msg


def outside_cycle_paths(ctx: Ctx, which: str, repo: Path, commits) -> list[str]:
    """Paths an outgoing commit changes that the cycle itself may not commit (an amended auto commit keeps its
    subject and trailer but may carry anything): public_auto and the public entries' template files for the public
    repository, `files/<id>/...` for the store."""
    pats = ctx.manifest["public_auto"]
    templates = public_map(ctx) if which == "public" else {}
    ok = (lambda p: p in templates or match_public(p, pats)) if which == "public" \
        else (lambda p: p.startswith("files/") and p.count("/") >= 2)
    return [f"{c['sha'][:8]}:{p}" for c in commits for p in changed_paths(repo, c["sha"]) if not ok(p)]


def _push_checked(ctx, which, repo, up, commits, tip, tracking) -> tuple[bool, str]:
    if not all(c["msg"].startswith(AUTO_PREFIX) and AUTO_TRAILER in c["msg"].splitlines() for c in commits):
        return False, "a hand commit is in the outgoing range; automatic push stopped"
    stray = outside_cycle_paths(ctx, which, repo, commits)
    if stray:
        return False, "an outgoing commit changes paths the cycle may not commit (amended?): " + ", ".join(stray[:3])
    found = guard_range(repo, f"{tracking}..{tip}", make_scanner(ctx, "public" if which == "public" else "private", False))
    if found:
        return False, "guard blocked the push: " + "; ".join(f"{f.where}:{f.line} {f.kind}" for f in found[:5])
    url, why = push_target(ctx, which, repo, up[0])
    if url is None:
        return False, why
    # push the exact commit that was checked, to the verified URL itself (a remote name can fan out to several URLs),
    # and never any tag (push.followTags would add annotated tags the guard has not seen)
    r = git(repo, "push", "--no-follow-tags", url, f"{tip}:{up[1]}", check=False, timeout=120)
    if r.returncode:
        return False, r.stderr.decode("utf-8", "replace").strip()[:300] or "push failed"
    git(repo, "update-ref", tracking, tip, check=False)      # a push by URL leaves the tracking ref behind: advance it
    return True, "pushed"


def launch_push(ctx: Ctx, which: str) -> None:
    """Detached worker: the gh call and the network push cost no session time."""
    cmd = [sys.executable, str(Path(__file__).resolve()), "--root", str(ctx.root), "push", "--store", which]
    kw: dict = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)


def cycle_repo(ctx: Ctx, which: str, repo: Path, event: str, mode: str, scope: Scope, push) -> list[str]:
    out: list[str] = []
    busy = op_in_progress(repo)
    if busy:
        return [f"envsync: {which}: a {busy} is in progress; sync skipped for this repository"]
    state, note = fetch_ff(repo)
    if state != "ok":
        return [f"envsync: {which}: {note}; sync stopped for this repository"]
    if outgoing_count(repo) == 0 and read_last_push(ctx).get(which, {}).get("ok") is False:
        record_last_push(ctx, which, True, "nothing outstanding")
    results = reconcile_all(ctx, mode, scope.entries, which=which)
    out += format_results(results)
    blocked = {r.entry for r in results if r.action in ("conflict", "error", "refused")}
    # only template members that a capture wrote or deleted, and only while the file still holds the captured
    # bytes: a hand edit after the capture is left unstaged and reported (never a whole entry directory)
    # and only for an entry in this scope that reconciled cleanly (no conflict, error or refusal)
    lead, templates = ("files/" if which == "private" else "workspace/"), public_map(ctx)
    owner = (lambda p: p.split("/")[1]) if which == "private" else templates.get
    pending = {p: h for p, h in read_pending(ctx).items() if p.startswith(lead) and not deny_listed(os.path.basename(p))
               and owner(p) is not None and (scope.entries is None or owner(p) in scope.entries)
               and owner(p) not in blocked}
    paths, edited = [], []
    for p, h in pending.items():
        (paths if sha(read_bytes(repo / p)) == h else edited).append(p)
    if edited:
        out += [f"envsync: {which}: {p} changed after the capture; left unstaged (commit it by hand)" for p in edited]
        write_pending(ctx, {p: h for p, h in read_pending(ctx).items() if p not in edited})
    if which == "public":
        paths += expand_public(ctx, scope.public)
    scanner = make_scanner(ctx, "public" if which == "public" else "private", False)
    try:
        lines, done = commit_paths(ctx, which, repo, paths, event, scanner)
        out += lines
        if done:
            write_pending(ctx, {p: h for p, h in read_pending(ctx).items() if p not in paths})
        if outgoing_count(repo):
            push(ctx, which)
    except GitError as e:
        out.append(f"envsync: {which}: {e}")
    return out


def run_cycle(ctx: Ctx, event: str, mode: str, scope: Scope = Scope(), push=None) -> list[str]:
    """One cycle for both repositories under the OS lock (PostToolUse does not wait for it)."""
    push = push or launch_push
    quiet = event == "post-tool-use"          # PostToolUse skips when locked; Stop catches up
    with file_lock(ctx.envdir / "lock", 0 if quiet else LOCK_WAIT) as got:
        if not got:
            return [] if quiet else ["envsync: another cycle holds the lock; skipped"]
        check_store_separate(ctx)
        out: list[str] = []
        for which in ("public", "private"):
            repo = repo_of(ctx, which)
            if repo is None or not (repo / ".git").exists():
                continue
            mine = scope.entries is None or any(entry_store(e) == which and e["id"] in scope.entries
                                                for e in ctx.manifest["entries"])
            if (which == "public" and scope.public == () and not mine) or (which == "private" and not mine):
                continue                        # PostToolUse hit only the other repository
            out +=cycle_repo(ctx, which, repo, event, mode, scope, push)
        if event == "session-start":
            for which, rec in read_last_push(ctx).items():
                if rec.get("ok") is False:
                    out.append(f"envsync: last {which} push failed ({rec.get('time', '?')}): {rec.get('message', '')}")
        return out


# --- hooks (design: Hooks, Peers) ---------------------------------------------------------------
def is_lead_session(hook_input: dict, env, root) -> bool:
    """A positive lead signal before any git or file operation: the session runs at the workspace root itself (not
    in this repository, a subfolder or a worktree), interactively, with this repository a real clone."""
    if "ENVSYNC_DISABLE" in env or env.get("CLAUDE_CODE_ENTRYPOINT") != "cli":     # present, with any value
        return False
    cwd = hook_input.get("cwd")
    if not cwd or not root:
        return False
    try:
        # lenient on purpose: a manifest that is broken otherwise is reported by the lead's own cycle
        ws = workspace_path(Path(root), load_toml(Path(root) / "env" / "manifest.toml"))
    except EnvError:
        return False
    if os.path.normcase(os.path.realpath(cwd)) != os.path.normcase(os.path.realpath(ws)):
        return False
    return (Path(root) / ".git").is_dir()      # a linked worktree has a .git file


def post_tool_scope(ctx: Ctx, file_path, cwd: str) -> Scope | None:
    """Which entry or public path an edited file belongs to; None = a miss (exit at once)."""
    if not isinstance(file_path, str) or not file_path:
        return None
    try:
        refuse_dotdot(file_path)
    except EntryError:
        return None
    p = Path(os.path.abspath(file_path if os.path.isabs(file_path) else os.path.join(cwd, file_path)))
    if is_within(p, ctx.root):
        rel = p.relative_to(ctx.root).as_posix() if norm(p) != norm(ctx.root) else ""
        if rel and match_public(rel, ctx.manifest["public_auto"]):
            return Scope(frozenset(), (rel,))
    for e in ctx.manifest["entries"]:
        try:
            live, _ = live_location(ctx, e)
        except EntryError:
            continue
        if e.get("kind", "file") == "file" and norm(p) == norm(live):
            return Scope(frozenset({e["id"]}), ())
        if e.get("kind") == "dir" and norm(p.parent) == norm(live) and match_include(p.name, e.get("include", ["*"])) \
                and not deny_listed(p.name):
            return Scope(frozenset({e["id"]}), ())
    return None


def run_hook(event: str, root_arg: str | None, env, stdin_text: str, push=None, run_gh=None) -> int:
    """Always returns 0: hooks report, they never block the session."""
    try:
        try:
            hi = json.loads(stdin_text) if stdin_text.strip() else {}
        except ValueError:
            hi = {}
        root = root_arg or find_root(None)
        if not isinstance(hi, dict) or not is_lead_session(hi, env, root):
            return 0
        ctx = load_ctx(Path(root), env, run_gh)
        mode, scope = "capture", Scope()
        if event == "session-start":
            mode = "sync"
        elif event == "post-tool-use":
            scope = post_tool_scope(ctx, (hi.get("tool_input") or {}).get("file_path"), hi["cwd"])
            if scope is None:
                return 0
        for line in run_cycle(ctx, event, mode, scope, push):
            print(line)
    except Exception as e:      # noqa: BLE001 - a hook must never raise into the session
        print(f"envsync: hook error: {e.__class__.__name__}: {e}")
    return 0


# --- command line -------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help="this repository (default: the one holding this file)")
    ap = argparse.ArgumentParser(prog="envsync", description="Capture and restore a workspace's AI environment.")
    ap.add_argument("--root", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", parents=[common], help="show what sync would do (no writes)")
    for name in ("sync", "capture", "apply"):
        sp = sub.add_parser(name, parents=[common], help=f"{name} entries (no git)")
        sp.add_argument("--dry-run", action="store_true")
        if name != "sync":
            sp.add_argument("--force", action="store_true", help="the chosen direction wins where live and repo differ")
            sp.add_argument("ids", nargs="*", metavar="ID")
    g = sub.add_parser("guard", parents=[common], help="scan for private values")
    grp = g.add_mutually_exclusive_group()
    grp.add_argument("--staged", action="store_true")
    grp.add_argument("--all", action="store_true")
    grp.add_argument("--range", metavar="A..B|REV", help="A..B, or one REV for its whole history (initial commit included)")
    grp.add_argument("--message-file", metavar="F")
    g.add_argument("--new-ref", action="store_true",
                   help="with --range REV: a new remote ref; skip commits already on any remote ref")
    g.add_argument("--generic", action="store_true", help="skip private values (CI mode)")
    g.add_argument("--store", choices=("private", "public"), help="override the inferred repository")
    g.add_argument("--destination", metavar="URL", help="refuse unless a push to URL is allowed for this repository")
    g.add_argument("paths", nargs="*", metavar="PATH")
    h = sub.add_parser("hook", parents=[common], help="Claude Code hook entry point")
    h.add_argument("event", choices=("session-start", "post-tool-use", "stop"))
    pu = sub.add_parser("push", parents=[common], help="guarded fast-forward push of envsync commits")
    pu.add_argument("--store", choices=("private", "public"), default="public")
    return ap


def print_findings(found: list[Finding]) -> int:
    for f in found:
        print(f"{f.where}:{f.line}: {f.kind} {f.detail}".rstrip(), file=sys.stderr)
    print(f"envsync guard: {len(found)} finding(s)" if found else "envsync guard: clean")
    return 1 if found else 0


def cmd_guard(args, ctx: Ctx) -> int:
    mode = args.store or ("private" if ctx.store and is_within(Path.cwd(), ctx.store) else "public")
    repo = ctx.store if mode == "private" else ctx.root
    if repo is None:
        raise EnvError("--store private needs private_store in local.toml")
    scan = make_scanner(ctx, mode, args.generic)
    found: list[Finding] = []
    if args.destination is not None:       # the pre-push hook passes the URL git is about to push to
        why = destination_problem(ctx, mode, [args.destination] if args.destination else [])
        if not why and mode == "private":                 # a manual push to a store that became public is refused too
            why = visibility_problem(ctx, args.destination)
        if why:
            found.append(Finding("push destination", 0, "destination", why))
    if args.staged:
        found += guard_staged(repo, scan)
    elif args.all:
        found += guard_all(repo, scan)
    elif args.range:
        found += guard_range(repo, args.range, scan, args.new_ref)
    elif args.message_file:
        found += guard_message(Path(args.message_file).read_text("utf-8", "replace"), scan)
    elif args.paths:
        found += guard_paths(ctx.root, args.paths, scan)
    elif args.destination is None:
        raise EnvError("guard needs --staged, --all, --range, --message-file, --destination or PATH...")
    return print_findings(found)


def main(argv=None, *, env=None, stdin=None, run_gh=None, push=None) -> int:
    """Test seams: env, stdin (text), run_gh (gh runner), push (callable(ctx, which))."""
    env = os.environ if env is None else env
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    except (AttributeError, OSError):
        pass
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "hook":
            text = stdin if stdin is not None else ("" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read())
            return run_hook(args.event, args.root, env, text, push, run_gh)
        ctx = load_ctx(find_root(args.root), env, run_gh)
        if args.cmd == "guard":
            return cmd_guard(args, ctx)
        if args.cmd == "push":
            ok, msg = push_repo(ctx, args.store)
            print(f"envsync: push {args.store}: {msg}")
            return 0 if ok else 1
        mode = "sync" if args.cmd == "status" else args.cmd
        dry = args.cmd == "status" or getattr(args, "dry_run", False)
        force = mode if getattr(args, "force", False) else None
        results = reconcile_all(ctx, mode, getattr(args, "ids", None) or None, force, dry)
        lines = format_results(results, dry)
        print("\n".join(lines) if lines else "envsync: nothing to do")
        return 1 if any(r.action in ("conflict", "error", "refused") for r in results) else 0
    except EnvError as e:
        print(f"envsync: error: {e}", file=sys.stderr)
        return 2
    except GitError as e:
        print(f"envsync: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
