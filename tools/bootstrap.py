#!/usr/bin/env python3
"""Bootstrap a workspace: clone repositories, create local.toml, install git hooks, first apply.

Dry run by default: without --apply nothing is written and every step prints what it would do.
Spec: docs/design.md (Bootstrap). Standard library only, Python >= 3.11.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import envsync as es  # noqa: E402

HOOKS = ("pre-commit", "commit-msg", "pre-push")
MARKER = "# envsync-managed"


def say(msg: str) -> None:
    print(f"bootstrap: {msg}")


def git_clone(url: str, dest: Path) -> bool:
    r = subprocess.run(["git", "clone", "--quiet", url, str(dest)], capture_output=True, text=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode:
        say(f"clone of {dest.name} failed: {r.stderr.strip()[:200]}")
    return r.returncode == 0


def clone_missing(ctx: es.Ctx, apply: bool) -> bool:
    """Step 1: clone every missing [[repo]] into the workspace root (and the private store); an existing checkout
    is never touched."""
    ok = True
    targets = [(r["path"], ctx.workspace / r["path"], r["url"]) for r in ctx.manifest["repos"]]
    if ctx.store and ctx.local.get("remote"):
        targets.append(("private store", ctx.store, ctx.local["remote"]))
    for label, dest, url in targets:
        try:
            if label != "private store":
                es.safe_path(label, dest, ctx.workspace, f"repo {label}")
        except es.EntryError as e:
            say(f"refused: {e}")
            ok = False
            continue
        if dest.exists():
            say(f"{label}: exists, left alone")
        elif apply:
            cloned = git_clone(url, dest)
            say(f"{label}: cloned" if cloned else f"{label}: not cloned")
            ok = cloned and ok
        else:
            say(f"{label}: would clone")
    return ok


def ensure_local_toml(ctx: es.Ctx, apply: bool, env) -> tuple[es.Ctx, bool]:
    """Step 2: create local.toml from the example when missing; list undefined variables and stop."""
    path = ctx.root / "local.toml"
    if not path.exists():
        example = ctx.root / "env" / "local.example.toml"
        if apply and example.exists():
            shutil.copyfile(example, path)
            say("created local.toml from env/local.example.toml; fill in the values")
            ctx = es.load_ctx(ctx.root, env, ctx.run_gh)
        else:
            say("local.toml: would create it from env/local.example.toml")
    missing = es.undefined_vars(ctx)
    if missing:
        say("undefined variables (set them in local.toml [vars] or the environment): " + ", ".join(missing))
    if not ctx.store:
        say("no private_store in local.toml: entries stay skipped until it is set")
    return ctx, not missing


def hook_wrapper(root: Path, name: str, which: str) -> str:
    r = root.as_posix().replace("'", "'\\''")
    return (f"#!/bin/sh\n{MARKER}: reinstall with tools/bootstrap.py --apply\n"
            f"ENVSYNC_ROOT='{r}' ENVSYNC_STORE={which}\nexport ENVSYNC_ROOT ENVSYNC_STORE\n"
            f"exec sh '{r}/tools/git-hooks/{name}' \"$@\"\n")


def install_hooks(ctx: es.Ctx, repo: Path, which: str, apply: bool) -> bool:
    """Step 3: wrappers in the repository's hooks directory; a foreign hook is never overwritten."""
    hooks = Path(os.path.abspath(repo / es.gout(repo, "rev-parse", "--git-path", "hooks")))
    ok = True
    for name in HOOKS:
        target = hooks / name
        if target.exists() and MARKER not in target.read_text("utf-8", "replace"):
            say(f"{which} {name}: a different hook exists; not overwritten")
            ok = False
        elif apply:
            hooks.mkdir(parents=True, exist_ok=True)
            target.write_text(hook_wrapper(ctx.root, name, which), "utf-8", newline="\n")
            target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            say(f"{which} {name}: installed")
        else:
            say(f"{which} {name}: would install")
    return ok


def check_identities(ctx: es.Ctx) -> bool:
    """The guard refuses any identity but a noreply address; stop early with a clear message."""
    ok = True
    for which, repo in (("public", ctx.root), ("private store", ctx.store)):
        if repo and (repo / ".git").exists():
            why = es.check_identity_now(repo)
            if why:
                say(f"{which}: {why}; set it with: git -C <repo> config user.email <id>+<name>@users.noreply.github.com")
                ok = False
    return ok


def uninstall(root: Path, apply: bool, purge: bool, env=None, run_gh=None) -> int:
    root = Path(os.path.abspath(root))
    local = root / "local.toml"
    envdir = root / ".envsync"
    hooks = []
    repos = [("public", root)]
    store = None
    if local.is_file():
        try:
            ctx = es.load_ctx(root, env, run_gh, lenient=True)
            store = ctx.store
            if store:
                repos.append(("private store", store))
        except (es.EnvError, es.GitError):
            # An unusable local config cannot authorize removal; report it below.
            ctx = None
    for which, repo in repos:
        if repo and (repo / ".git").exists():
            try:
                hookdir = Path(os.path.abspath(repo / es.gout(repo, "rev-parse", "--git-path", "hooks")))
            except es.GitError:
                continue
            for name in HOOKS:
                path = hookdir / name
                if path.is_file() and MARKER in path.read_text("utf-8", "replace"):
                    hooks.append((which, path))
    installed = local.exists() or envdir.exists() or hooks
    if not installed:
        say("nothing installed")
        return 0
    if not local.exists() and envdir.exists() and not (envdir / "state.json").exists() and not hooks:
        if es.is_reparse(envdir):
            say(f"refused: unsafe path {envdir}")
            return 1
        with es.file_lock(envdir / "lock", 0) as acquired:
            if not acquired:
                say("refused: envsync lock is busy")
                return 1
            backups = envdir / "backups"
            if purge and backups.exists():
                if es.is_reparse(backups) or any(es.is_reparse(p) for p in backups.rglob("*")):
                    say(f"refused: unsafe path {backups}")
                    return 1
                say(("removed " if apply else "would remove ") + str(backups))
                if apply:
                    shutil.rmtree(backups)
            for item in envdir.iterdir():
                if item.name not in ("lock", "backups"):
                    say(f"kept {item}: unknown envsync state")
        if apply and all(p.name == "lock" for p in envdir.iterdir()):
            (envdir / "lock").unlink(missing_ok=True)
            envdir.rmdir()
        return 0
    try:
        ctx = es.load_ctx(root, env, run_gh, lenient=True)
    except (es.EnvError, es.GitError) as e:
        say(f"refused: cannot inspect configuration ({e}); repair local.toml first")
        return 1
    if envdir.exists() and es.is_reparse(envdir):
        say(f"refused: unsafe path {envdir}")
        return 1
    if envdir.exists() and not envdir.is_dir():
        say(f"refused: unsafe path {envdir}")
        return 1
    if envdir.exists() and es.is_reparse(envdir / "lock"):
        say(f"refused: unsafe path {envdir / 'lock'}")
        return 1
    lock_ctx = es.file_lock(envdir / "lock", 0) if envdir.exists() else None
    if lock_ctx:
        acquired = lock_ctx.__enter__()
        if not acquired:
            lock_ctx.__exit__(None, None, None)
            say("refused: envsync lock is busy")
            return 1
    try:
        result = _uninstall_locked(root, apply, purge, envdir, local, hooks, repos, ctx, store)
    finally:
        if lock_ctx:
            lock_ctx.__exit__(None, None, None)
    if apply and envdir.exists() and all(p.name == "lock" for p in envdir.iterdir()):
        (envdir / "lock").unlink(missing_ok=True)
        envdir.rmdir()
    return result


def _uninstall_locked(root, apply, purge, envdir, local, hooks, repos, ctx, store):
    public_entries = [e for e in ctx.manifest["entries"] if es.entry_store(e) == "public"]
    active = (envdir / "state.json").exists() or bool(hooks)
    resolved = []
    for entry in public_entries:
        try:
            item = es.resolve_entry(ctx, entry)
            resolved.append((entry, item))
            active = active or item.live.exists()
        except es.EnvError as e:
            say(f"kept {entry['id']}: refused unsafe public path ({e})")
            return 1
    if active:
        policy = root / ".envsync" / "policy"
        if policy.exists():
            say("refused: run python tools/policy.py uninstall --apply first")
            return 1
    pending = envdir / "pending.json"
    if active and pending.exists():
        try:
            value = pending.read_text("utf-8").strip()
            if value and json.loads(value) not in ({}, []):
                say("refused: pending work exists; run python tools/envsync.py sync first")
                return 1
        except (OSError, ValueError):
            say("refused: pending.json cannot be verified; run python tools/envsync.py sync first")
            return 1
    conflicts = envdir / "conflicts"
    if active and conflicts.exists() and any(conflicts.iterdir()):
        say("refused: conflicts exist; resolve them before uninstall")
        return 1
    if not active:
        actions = []
        if local.exists():
            actions.append((local, "local.toml"))
        backups = envdir / "backups"
        if purge and backups.exists():
            actions.append((backups, "backups"))
        elif backups.exists():
            say(f"kept {backups}: backups")
        for item, reason in actions:
            if es.is_reparse(item) or (item.is_dir() and any(es.is_reparse(p) for p in item.rglob("*"))):
                say(f"refused: unsafe path {item}")
                return 1
            say(("removed " if apply else "would remove ") + str(item))
            if apply:
                shutil.rmtree(item) if item.is_dir() else item.unlink(missing_ok=True)
        _remove_empty_envdir(envdir, apply)
        return 0
    results = es.reconcile_all(ctx, "sync", dry=True)
    if any(r.action not in ("none", "record", "skip") for r in results):
        say("refused: sync would change files; run python tools/envsync.py sync first")
        return 1
    for which, repo in repos:
        if not repo or not (repo / ".git").exists():
            continue
        dirty = es.gout(repo, "status", "--porcelain")
        ahead = es.gout(repo, "rev-list", "--count", "@{u}..HEAD", check=False)
        if dirty.strip() or not ahead.isdigit() or int(ahead):
            say(f"refused: {which} has uncommitted or unpushed commits; push/commit first")
            return 1
    actions = []
    for entry, resolved_entry in resolved:
        live = resolved_entry.live
        template = resolved_entry.tpl / live.name   # tpl is the template directory
        if live.is_file():
            if live.read_bytes() == template.read_bytes():
                actions.append((live, "public file"))
            else:
                say(f"kept {live}: modified public file")
    for _, path in hooks:
        actions.append((path, "managed hook"))
    # State children are enumerated explicitly and remove recursively only after no symlink components survive.
    state_paths = []
    if envdir.exists():
        for item in envdir.iterdir():
            if item.name == "lock":
                continue
            if item.name == "backups":
                if purge:
                    state_paths.append((item, "backups"))
                else:
                    say(f"kept {item}: backups")
            elif item.name in ("state.json", "pending.json", "last_push.json", "public_remote", "conflicts"):
                state_paths.append((item, "envsync state"))
            else:
                say(f"kept {item}: unknown envsync state")
    if purge and local.exists():
        actions.append((local, "local.toml"))
    elif local.exists():
        say(f"kept {local}: local configuration")
    for path, reason in actions + state_paths:
        if es.is_reparse(path) or (path.is_dir() and any(es.is_reparse(p) for p in path.rglob("*"))):
            say(f"refused: unsafe path {path}")
            return 1
        if reason == "public file":
            item = next(item for _, item in resolved if item.live == path)
            if path.read_bytes() != (item.tpl / path.name).read_bytes():   # recheck: an edit since planning is kept
                say(f"kept {path}: modified public file")
                continue
        say(("removed " if apply else "would remove ") + str(path))
        if apply:
            if path.is_dir() and not es.is_reparse(path):
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
    if apply:
        # Prune only the directories that removed public files left empty, up to the workspace root.
        workspace = Path(os.path.abspath(ctx.workspace))
        for path, reason in actions:
            if reason != "public file":
                continue
            parent = path.parent
            while parent != workspace and es.is_within(str(parent), str(workspace)):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
    if not apply and envdir.exists():
        remaining = [p for p in envdir.iterdir() if p.name not in {x.name for x, _ in state_paths}]
        if not remaining and not any(reason == "backups" for _, reason in state_paths):
            say(f"would remove {envdir / 'lock'}")
            say(f"would remove {envdir}")
    if store:
        say(f"kept {store}: private store clone")
    return 0


def _remove_empty_envdir(envdir, apply):
    if not envdir.exists():
        return
    remaining = [p for p in envdir.iterdir() if p.name != "lock"]
    if remaining:
        return
    say(("removed " if apply else "would remove ") + str(envdir / "lock"))
    say(("removed " if apply else "would remove ") + str(envdir))


def run(root: Path, apply: bool, env=None, run_gh=None) -> int:
    ctx = es.load_ctx(root, env, run_gh, lenient=True)   # an include may live in the private store, not cloned yet
    say("applying" if apply else "dry run (use --apply to make changes)")
    ok = clone_missing(ctx, apply)
    if apply:                                            # strict from here: a missing include now fails closed
        ctx = es.load_ctx(root, env, run_gh)
    ctx, vars_ok = ensure_local_toml(ctx, apply, env)
    if not vars_ok:
        return 1
    if apply and ctx.store and not ctx.store.exists():
        ok = clone_missing(ctx, apply) and ok            # the store path only became known now
    if ctx.store:                                        # a real, separate clone: else one guard would replace the other
        es.check_store_static(ctx.root, ctx.store)
        es.check_store_separate(ctx)
    if not check_identities(ctx):
        return 1
    if apply and (ctx.root / ".git").exists():
        es.public_remote_url(ctx)                        # records the single push URL; pushes must match it
        say("public remote recorded")
    for which, repo in (("public", ctx.root), ("private", ctx.store)):
        if repo and (repo / ".git").exists():
            ok = install_hooks(ctx, repo, which, apply) and ok
        elif repo:
            say(f"{which}: not a git repository yet; hooks not installed")
    for line in es.format_results(es.reconcile_all(ctx, "sync", dry=True), dry=True) or ["nothing to do"]:
        say(f"status: {line}")
    if apply:
        results = es.reconcile_all(ctx, "apply")
        for line in es.format_results(results):
            say(line)
        if any(r.action in ("error", "conflict", "refused") for r in results):
            say("apply reported errors or conflicts; exit status 1")
            ok = False
    return 0 if ok else 1


def main(argv=None, env=None, run_gh=None) -> int:
    ap = argparse.ArgumentParser(prog="bootstrap", description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=None)
    ap.add_argument("--apply", action="store_true", help="perform the steps (default: dry run)")
    ap.add_argument("--uninstall", action="store_true", help="remove envsync installation")
    ap.add_argument("--purge", action="store_true", help="also remove local.toml and backups")
    args = ap.parse_args(argv)
    try:
        root = es.find_root(args.root)
        if args.uninstall:
            return uninstall(root, args.apply, args.purge, env, run_gh)
        if args.purge:
            raise es.EnvError("--purge requires --uninstall")
        return run(root, args.apply, env, run_gh)
    except (es.EnvError, es.GitError) as e:
        print(f"bootstrap: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
