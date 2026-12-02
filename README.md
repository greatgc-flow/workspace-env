# workspace-env

One workspace folder, one git repository that carries the workspace's AI environment: rule files, the list of project
repositories, and copies of the out-of-tree configuration the AIs depend on (CLI settings, memory, model profiles).
Every change is captured into git at once and every session starts from the repository state, so a new machine is
restored with one command and every environment change has a history.

The workspace root is a plain folder; this repository is a clone at `<workspace>/workspace-env/`. The rule files the AI
CLIs read at the workspace root (`CLAUDE.md`, `AGENTS.md`, `.claude/`) are synced from templates under `workspace/`.
The repository is public. Free-prose configuration and private values live in a separate **private store**
repository, cloned inside this one and ignored by it; machine paths stay in an untracked `local.toml`. The design and
its decisions are in `docs/design.md`. Standard library only, Python 3.11 or newer, Windows and Linux.

## Bootstrap

```text
cd <workspace root>                               # a plain folder: in no git checkout (no .git here or above)
git clone <url> workspace-env && cd workspace-env
python tools/bootstrap.py            # dry run: prints what it would clone, create, install, apply
python tools/bootstrap.py --apply    # clones the repositories into the workspace root, writes local.toml, installs the git hooks, applies
```

If `local.toml` has undefined variables the run lists them and stops; fill them in (see `env/local.example.toml`) and
run it again. Each repository's `user.email` must be a noreply address (`<id>+<name>@users.noreply.github.com`), or the
guard refuses the hook commits and bootstrap says so. Open the AI CLI in the workspace root, not in `workspace-env/`.

## Daily use

```text
python tools/envsync.py status            # what sync would do
python tools/envsync.py sync              # reconcile every entry, both directions
python tools/envsync.py capture [ID...]   # live -> template only    (--force: live wins)
python tools/envsync.py apply [ID...]     # template -> live only    (--force: repo wins)
```

Claude Code hooks (`SessionStart`, `PostToolUse`, `Stop`) run `tools/envsync.py hook <event>`: they fetch, fast-forward,
reconcile, commit only the intended paths through an isolated index, guard the commit and push in a detached process.
They act only in the lead's interactive session whose working directory is the workspace root. A conflict (both sides
changed) is never merged: both versions are written to `.envsync/conflicts/<entry>/` and the resolve commands are
printed. The tools find their repository from their own location (or `--root`), never from the working directory.

## Reuse in another workspace

Copy `tools/`, `tests/` and `.github/` into a git repository cloned at `<workspace>/<name>/`, write its
`env/manifest.toml` (`workspace`, repos, `env_vars`, entries, `public_auto`), put the root rule files under
`workspace/` (one explicit `store = "public"` file entry each), and run `tools/bootstrap.py`. Nothing
workspace-specific is built in.

## The guard

`envsync guard` fails on e-mail addresses, token shapes, every `[private]` value and path-like variable value in every
spelling (local runs only), and raw local paths (a drive letter followed by a separator, a UNC share, a home folder
under a Unix-style home root, an MSYS drive path under its Users folder). It has no exemptions: documentation
describes path shapes in words. It runs from the git `pre-commit`, `commit-msg` and `pre-push` hooks installed by
bootstrap, and in CI as `guard --all --generic`. `--no-verify` bypasses git hooks, so the automatic commit path never
uses it. `[private]` values must be single-line (a value with CR or LF is refused at load).

Residual risks (accepted in the design): a CLI writing its own config during the milliseconds between the live
re-check and the atomic replace loses that write (the backup and the report name what was replaced); an unknown
private name typed into a public rule file is published at once.

First adoption in an existing workspace: scrub tracked text of local paths and other projects' names, run
`guard --all` and `guard --range HEAD` (one revision = its whole history, initial commit and merge resolutions
included) before the first push, then enable the hooks.

## Tests

`python -m pytest -q` (no network; local bare repositories stand in for remotes, `gh` is injected).
