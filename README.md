# workspace-env

One workspace, one git repository that carries the workspace's AI environment: rule files, the list of project
repositories, and copies of the out-of-tree configuration the AIs depend on (CLI settings, memory, model profiles).
Every change is captured into git at once and every session starts from the repository state, so a new machine is
restored with one command and every environment change has a history.

The repository is public. Free-prose configuration and private values live in a separate **private store**
repository; machine paths stay in an untracked `local.toml`. The design and its decisions are in `docs/design.md`.
Standard library only, Python 3.11 or newer, Windows and Linux.

## Bootstrap

```text
git clone <url> X:\path && cd X:\path
python tools/bootstrap.py            # dry run: prints what it would clone, create, install, apply
python tools/bootstrap.py --apply    # clones, writes local.toml, installs the git hooks, applies
```

If `local.toml` has undefined variables the run lists them and stops; fill them in (see `env/local.example.toml`) and
run it again. Each repository's `user.email` must be a noreply address (`<id>+<name>@users.noreply.github.com`), or the
guard refuses the hook commits and bootstrap says so.

## Daily use

```text
python tools/envsync.py status            # what sync would do
python tools/envsync.py sync              # reconcile every entry, both directions
python tools/envsync.py capture [ID...]   # live -> template only    (--force: live wins)
python tools/envsync.py apply [ID...]     # template -> live only    (--force: repo wins)
```

Claude Code hooks (`SessionStart`, `PostToolUse`, `Stop`) run `tools/envsync.py hook <event>`: they fetch, fast-forward,
reconcile, commit only the intended paths through an isolated index, guard the commit and push in a detached process.
They act only in the lead's interactive session at the workspace root. A conflict (both sides changed) is never merged:
both versions are written to `.envsync/conflicts/<entry>/` and the resolve commands are printed.

## Reuse in another workspace

Copy `tools/`, `tests/` and `.github/` into that workspace's own git repository, write its `env/manifest.toml` (repos,
`env_vars`, entries, `public_auto`, `[guard] allow`), and run `tools/bootstrap.py`. The tools take the root from
`--root` (default: the git top level that holds `env/manifest.toml`); nothing workspace-specific is built in.

## The guard

`envsync guard` fails on e-mail addresses, token shapes, every `[private]` value and path-like variable value in every
spelling (local runs only), and raw local paths (drive letters, `/home/<name>/`, `/Users/<name>/`). It runs from the
git `pre-commit`, `commit-msg` and `pre-push` hooks installed by bootstrap, and in CI as `guard --all --generic`.
`--no-verify` bypasses git hooks, so the automatic commit path never uses it. `[guard] allow` lists exact literals that
may pass, each with a reason (for example the neutral `X:\path` used above).

Residual risks (accepted in the design): a CLI writing its own config during the milliseconds between the live
re-check and the atomic replace loses that write (the backup and the report name what was replaced); an unknown
private name typed into a public rule file is published at once.

First adoption in an existing workspace: scrub tracked text of local paths and other projects' names, run
`guard --all` and `guard --range HEAD` (one revision = its whole history, initial commit and merge resolutions
included) before the first push, then enable the hooks.

## Tests

`python -m pytest -q` (no network; local bare repositories stand in for remotes, `gh` is injected).
