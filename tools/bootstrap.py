#!/usr/bin/env python3
"""Bootstrap a workspace: clone repositories, create local.toml, install git hooks, first apply.

Dry run by default: without --apply nothing is written and every step prints what it would do.
Spec: docs/design.md (Bootstrap). Standard library only, Python >= 3.11.
"""
from __future__ import annotations

import argparse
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
    args = ap.parse_args(argv)
    try:
        return run(es.find_root(args.root), args.apply, env, run_gh)
    except (es.EnvError, es.GitError) as e:
        print(f"bootstrap: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
