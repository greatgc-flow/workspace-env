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

## Use shared instructions

From a trusted clone with the policy files committed, try one task without installing anything.

```text
python tools/policy.py brief --source --case A --text
python tools/policy.py rehearse                 # generate deterministic T32 input; behavior is not run in CI
```

Paste the output once into the final task input. Choose `A` for software, `B` for source-based documents,
`C` for data or external operations, or `common` for general work. Repeat `--case` for mixed tasks.

To use a pinned version for an existing sibling project, replace `alpha` with its folder name.

```text
python tools/policy.py install --project alpha --case A --require unit
python tools/policy.py brief --project alpha --text
```

Replace `unit` with the project's required check ID. Repeat `--require` for more checks, or omit it for
delivery alone. For verification, record the JSON brief's `brief_digest` and the SHA-256 of the exact
final input bytes in both the report contract and the independent run records.

After a reviewed Git update, run `python tools/policy.py install` once per clone to refresh all enrolled projects.
No bootstrap, project edits or automatic prompt injection are involved. `python tools/policy.py status` reports
coverage. Expect exit 3 until delivery and verification are recorded and the inventory is accounted for.
See the [shared policy guide](docs/design/shared-policy.md) for routes, evidence, recovery and rollout.

For a clone on an older commit without `tools/policy.py`, fetch the target branch (`git -C <clone> fetch origin <branch>`) and run `python <runner-clone>/tools/policy.py --root <clone> install --commit <full-id>` from a newer runner; `<full-id>` must exist in `<clone>`, and the runner and commit should match.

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

## Uninstall

Both uninstall commands are dry runs unless `--apply` is supplied. Remove the shared policy store from this clone with
`python tools/policy.py uninstall --apply`; other `.envsync` sync state is preserved. Remove envsync with
`python tools/bootstrap.py --uninstall --apply`; modified public files, private configuration, the private store clone,
and (without `--purge`) `local.toml` and backups are kept. Add `--purge` to remove `local.toml` and backups too.
It refuses while the policy store is installed, sync work is pending or conflicting, or either clone has uncommitted
or unpushed commits: run the printed command first.

## Daily use

```text
python tools/envsync.py status            # what sync would do
python tools/envsync.py sync              # reconcile every entry, both directions
python tools/envsync.py capture [ID...]   # live -> template only    (--force: live wins)
python tools/envsync.py apply [ID...]     # template -> live only    (--force: repo wins)
```

The Claude Code `SessionStart` hook fetches, fast-forwards, reconciles, commits only the intended paths through an
isolated index, guards the commit and pushes in a detached process. It runs only in the lead's interactive session
at the workspace root. The lead also runs sync and push at [session close](docs/design.md#session-close).
When both sides change, envsync writes both versions to `.envsync/conflicts/<entry>/` and prints the resolve
commands. The tools find their repository from their own location or `--root`.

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
