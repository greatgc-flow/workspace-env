# workspace-env design

Status: frozen for implementation r3 (2026-12-02). Cross-family review: r1 cx.astra OBJECT (8 SAFETY, all accepted), r2 confirmation 74/100 (five refinements folded in below; one residual risk accepted under Decisions). Audience: the lead AI that runs a workspace, the owner, reviewers.

## Goal

One workspace = one git repository at the workspace root that carries the AI environment of that workspace:
rule files (`CLAUDE.md`, `AGENTS.md`, `.claude/`), the list of project repositories to clone, and copies of the
out-of-tree configuration the AIs depend on (CLI settings, memory, model profiles). Every change is captured into the
repository at once and every session starts from the repository state, so a new machine or a lost profile is restored
with one command, and every environment change has a history.

The repository is public. It holds the framework (tools, tests, CI, this design), the manifest and the workspace's
neutral rule files only. Everything else lives in the workspace's **private store**, a separate private git repository:
the captured out-of-tree configuration (it carries free prose, project names and trust paths that no pattern guard can
recognise as private) and the private variable values. Machine paths stay in an untracked `local.toml`. A guard can
only catch values it knows, so the design keeps unknown private text out of the public tree by placement, not by
pattern matching.

Non-goals: secrets (auth tokens, keyring entries) are never synced; project repositories keep their own git and are
only listed; no daemon, no file watcher.

## Layout

```text
README.md                  what it is, bootstrap in three commands
docs/design.md             this file
env/manifest.toml          repositories to clone, synced entries (paths use ${VAR})
env/local.example.toml     template for local.toml (variable names, no values)
tools/envsync.py           status | sync | capture | apply | guard | hook <event> (stdlib only, Python >= 3.11)
tools/git-hooks/           pre-commit, commit-msg, pre-push (guard), installed by bootstrap
tools/bootstrap.py         clone repositories, create local.toml, install git hooks, first apply
tests/                     pytest suite
.github/workflows/ci.yml   pytest on ubuntu and windows, generic guard over every tracked file
CLAUDE.md, AGENTS.md, .claude/   the workspace's own rule files, tracked directly (no templating)
local.toml, .envsync/      untracked: machine values, sync state, backups, locks, logs
<private store>/           separate private clone (path in local.toml): files/<entry>/..., vars.toml, CLAUDE.local.md
```

Reuse in another workspace: copy `tools/`, `tests/` and `.github/` into that workspace's own git repository, write its
own `env/manifest.toml`, run `tools/bootstrap.py`. The tools take the root from `--root` (default: the git top level
of the current directory that holds `env/manifest.toml`), so they carry no workspace-specific value.

## Manifest (`env/manifest.toml`, tracked)

```toml
schema = 1
env_vars = ["HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]   # read from the process environment
public_auto = ["CLAUDE.md", "AGENTS.md", ".claude/settings.json", ".claude/hooks/*.py", ".claude/skills/*/SKILL.md"]
# the only public paths a hook may commit (explicit files and one-level globs); code goes through pull requests

[[repo]]
path = "peerhub"
url = "https://github.com/<owner>/peerhub.git"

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

[[entry]]
id = "peerhub-models"
live = "${HOME}/.peerhub/config/models.toml"

[[entry]]
id = "agy-settings"
live = "${HOME}/.gemini/antigravity-cli/settings.json"
```

An entry is a file or a directory (`kind = "dir"`, flat, filtered by `include` globs). Every entry's template lives in
the private store (`files/<entry>/`); there is no public entry store in v1. A hardcoded deny list refuses any entry or
directory member matching `auth.json`, `*credentials*`, `*.pem`, `*.key`, `*token*`, `*.sqlite*`, `history.jsonl`,
`settings.local.json`, whatever the manifest says.

Path safety (checked before any read or write): entry ids match `[a-z0-9-]+`; every path is checked **before**
normalisation (a raw `..` segment anywhere is refused), then resolved and checked for containment in its declared root
(live root of the entry, store root, workspace root); the path itself **and every ancestor** up to its root must not be
a symlink, junction or other reparse point; the public tree, the private store and `.envsync/` must not overlap, except that the private store may sit inside the public tree as its own clone that the public repository ignores (owner rule, 2026-12-02: every repository worked on from the workspace is cloned under its root). An unreadable
or missing entry directory is an error for that entry, never a set of member deletions.

## Variables (`local.toml`, untracked)

```toml
include = []                       # optional: more var files, e.g. vars.toml in the private store
[vars]                             # machine values; WORKSPACE (the root) and env_vars are added automatically
CLAUDE_PROJECT_SLUG = "..."
[private]                          # strings that must never appear in a public commit
PROJ_A = "..."
```

Resolution: `WORKSPACE` = root; then `env_vars` from the environment; then `[vars]`, `[private]` and included files
(a name defined twice with different values is an error). A variable referenced by a manifest path or a template but
undefined is an error that names it. Two different variables whose rendered spellings collide (compared case-insensitively over every
modifier, so `A="Lab"` and `B="lab"` collide) are an error at capture: the choice of placeholder would be a guess that
decides trust paths on the next machine.

### Placeholders and round trip

Capture turns live text into a template by replacing variable values with placeholders; apply renders it back. A
path appears in several spellings, so a placeholder carries the spelling it replaced:

| Placeholder | Renders as | Seen in |
| --- | --- | --- |
| `${V}` | the value as defined | plain text, TOML literal strings |
| `${V:fwd}` | backslashes turned into `/` | JSON written by tools, shell commands |
| `${V:esc}` | every `\` doubled | JSON strings, TOML basic strings |
| `${V:lower}` | lower-cased (combinable: `${V:lower,esc}`) | tools that normalise paths (codex trust keys) |

Capture rules:

1. Candidates are every (variable, spelling) pair; replace longest rendered text first, so `${WORKSPACE}` wins over
   `${HOME}` when both match.
2. A match must end at a boundary: the next character is not a letter, digit, `_` or `-` (so a value never matches
   inside a longer name).
3. Matching is exact per spelling. A path in an unlisted case or spelling is left alone and the guard then stops the
   commit on it; nothing is guessed.
4. A literal `${` in live text is escaped as `$${`.
5. **Round-trip check:** after capture, `render(template) == live` byte for byte, or the entry stops with
   `not round-trippable` and nothing is written.

## Sync state and the reconciliation rule

`.envsync/state.json` holds, per entry and per member file, the hash of the **rendered** template under the current
variables (`repo`) and of the live bytes (`live`) at the last successful sync. Hashing the rendering, not the template
text, makes a changed variable value a repo-side change, so a moved path is applied instead of silently kept. One
reconciliation runs per member file:

| repo vs state | live vs state | action |
| --- | --- | --- |
| same | same | nothing |
| same | changed | capture (live -> template) |
| changed | same | apply (template -> live), backup first |
| changed | changed | if `render(template) == live`: record state; else **CONFLICT**: stop this entry and report |
| no state, both exist | | equal after render: record state; else CONFLICT |
| no state, one side only | | copy to the missing side |

Deletion counts as a change (hash `null`): a member deleted on one side and unchanged on the other is deleted on the
other side (live deletions go through backup). A conflict writes both versions to `.envsync/conflicts/<entry>/` and
reports the entry, both paths and the resolve commands (`envsync capture --force ID` or `envsync apply --force ID`).
`capture` and `apply` are the same reconciliation limited to one direction; an entry that needs the other direction
is reported, not touched.

Live writes: render, then validate the result (JSON or TOML parses when the file has that extension), write a
temporary file beside the target, re-read the live file and compare it with the hash the decision was made on (changed
= restart the reconciliation for that member, at most twice, then report), back up exactly those bytes to
`.envsync/backups/<UTC stamp>/<entry>/`, and replace atomically (`os.replace`). The newest 20 stamps are kept. Live writes happen only in
the SessionStart cycle (PostToolUse and Stop only capture), when the repository side changed. A CLI that writes its file
between the re-read and the replace can still lose that write: no OS-level lock excludes another program, so this is a
residual risk (see Decisions).

## Guard

`envsync guard` scans text (staged files, named files, file names, the commit message) and fails on:

- e-mail addresses (allowed: `noreply@` addresses in commit trailers);
- token shapes: GitHub (`gh[pousr]_`, `github_pat_`), OpenAI-style `sk-`, AWS `AKIA`, Google `AIza`, Slack `xox`,
  JWT, PEM private-key blocks, and `key|token|secret|password` assignments with a long literal value;
- every `[private]` value and every `[vars]` value that is a path, case-insensitive, in every spelling (local runs
  only);
- generic raw local paths: a drive-letter absolute path, `/c/Users/`, `/home/<name>/`, `/Users/<name>/`.

`[guard] allow` in the manifest lists exact literals that may pass (kept short; each needs a reason comment).
Placement: git `pre-commit`, `commit-msg` and `pre-push` hooks installed by bootstrap (local mode, knows
`local.toml`). `pre-push` scans every outgoing commit (`<remote tip>..<local>`: diffs, file names, messages, author and
committer identities), so an earlier local commit cannot slip out with a later clean one; the first public push runs
it over the whole history. The hooks' own commits call the guard before committing. CI runs the generic mode over
every tracked file. `--no-verify` bypasses git hooks, so the auto-commit path never uses it; a public push makes a leak
permanent, so the local guard, not CI, is the gate.

The private store runs only the token and e-mail checks, plus a remote check before every push: its push URL must
equal the `private_remote` in `local.toml`, differ from the public remote, and `gh repo view --json visibility` for that
push destination must say PRIVATE, checked on every push (no cache; the push runs detached, so the call costs no session
time); otherwise nothing is pushed and the next SessionStart reports it.

## Hooks (Claude Code, `.claude/settings.json`)

All hook commands use `$CLAUDE_PROJECT_DIR`, never an absolute path, and exit 0 on every failure (they report, they
never block the session). They act only in a lead session (see Peers); otherwise they exit before any git or file
operation.

| Event | Action | Cost |
| --- | --- | --- |
| SessionStart | fetch both repositories (10 s timeout; offline is fine), fast-forward each one that has no unpushed commits, then `sync`; print one line per applied, captured or conflicting entry; print nothing when clean | < 2 s |
| PostToolUse `Write\|Edit\|MultiEdit` | read `tool_input.file_path` from stdin; if it is inside an entry's live path or a `public_auto` path: run the same cycle as Stop for that entry or file only; otherwise exit at once | ~0.1 s on a miss |
| Stop | the cycle below for every entry and `public_auto` path | < 2 s plus background push |

The cycle, per repository: (1) fetch; if the remote advanced and the local branch has no unpushed commits,
fast-forward; if both advanced, stop that repository's sync and report (no rebase, no merge). (2) Reconcile against the
saved baselines, so a remote template change and a live change to the same member meet the conflict row of the table
instead of being merged by git. (3) Commit with an isolated index (`GIT_INDEX_FILE` in `.envsync/`, read from `HEAD`,
then only the intended paths added), so anything the lead staged by hand is never swept in. Then bring the ordinary
index in step for exactly those paths: where its entry still equals the old `HEAD` entry, set it to the new `HEAD`
entry (so the next hand commit does not undo the hook commit); where the lead staged something else for that path,
leave it and report. (4) Guard the new commit.
(5) Push only when every outgoing commit (`<remote tip>..HEAD`) is an envsync commit (message prefix and an
`Envsync-Auto: 1` trailer written by the cycle); a hand commit in the range stops the automatic push and is reported,
because the pattern guard cannot recognise an unknown private name. Push in a detached process, plain fast-forward only
(never forced); a rejected push is
recorded in `.envsync/last_push.json` and reported by the next SessionStart, and the baselines of a capture that has
not reached the remote stay as they are until a later cycle compares them with the remote.

Commits: one per cycle and repository, message `envsync: <event> <entry ids>`, author = the repository's configured
user. Framework code (`tools/`, `tests/`, `docs/`, CI) goes through a branch and a pull request as usual.

Concurrency: an OS-held lock (`msvcrt.locking` / `fcntl.flock` on `.envsync/lock`), held for the whole cycle and released
by the OS when the process ends, so a slow cycle never loses it to a timeout. PostToolUse skips when locked (Stop
catches up); SessionStart and Stop wait up to 10 s, then skip and report.

## Peers

PeerHub peers (cc, cx, ag) must not trigger git writes, and a worktree shares git state with its repository, so the
hooks require a positive lead signal before any pull, sync, commit or push: the hook input's `cwd` resolves to the
workspace root itself, the session is interactive (`CLAUDE_CODE_ENTRYPOINT=cli`; a headless `claude -p` peer reports
another entrypoint), and `ENVSYNC_DISABLE` is not set. Before the hooks are enabled, a cc peer ask with `-w` set to the
workspace root and to a worktree must show the hooks exiting without a write (adoption test). Lanes keep running in
their own worktree or folder, never the workspace root.

## Private store

Required for entries: `local.toml` sets `private_store` (path of the clone) and `private_remote` (its owner-approved
URL). Templates live in `files/<entry>/`; the hooks commit and push there with the same lock and cycle. It is also the
home for text private as a whole (a `CLAUDE.local.md` with other projects' paths, an entry like any other) and for
`vars.toml` holding the `[private]` values, so a new machine needs only the two clones and a short `local.toml`.
Without a private store, entries are skipped with one notice and only the public rule files sync.

## Bootstrap (`tools/bootstrap.py`)

1. Clone every `[[repo]]` that is missing (never touches an existing checkout; destinations pass the path checks).
2. Create `local.toml` from `env/local.example.toml` if missing; list undefined variables and stop until they are
   filled.
3. Install the git `pre-commit`, `commit-msg` and `pre-push` hooks in both repositories (guard, local mode).
4. `envsync status`, then `envsync apply` only with `--apply` (dry run by default).

## First adoption in this workspace

Before the first push: scrub tracked text of raw local paths and other projects' names (rule files, hook commands,
skills, `.claude/settings.json`; machine-only permissions move to `.claude/settings.local.json`, private notes to a
`CLAUDE.local.md` in the private store), run the local guard over everything and over the history, then push. Create
the private repository, capture the five out-of-tree entries into it, inspect the templates by eye, commit and push
them. Run the peer adoption test, then enable the hooks.

## Tests

Round trip on fixtures for every spelling (`esc` JSON, lower-case TOML keys, `fwd`), boundary matches, longest-first
order, `$${` escape, duplicate-value refusal; each row of the reconciliation table including deletions, first sync and
a changed variable value; the review's negative test (remote and live change different keys of one member from a common
baseline, then Stop before SessionStart: a reported conflict, both versions kept, nothing pushed); live write
re-check, validation failure and backup; path safety (traversal, symlink or junction member, overlapping roots,
unreadable directory is not a deletion); deny list; guard positives and negatives per pattern, private values in every
spelling, file names, commit messages, pre-push over several outgoing commits; isolated-index commit leaves hand-staged
changes alone, and a following hand commit keeps both the hook-added file and the hand-staged edit; an outgoing
range with a hand commit is not pushed; diverged repository stops; private remote check on every push; colliding
spellings across variables refused; `..` refused before normalisation; a member under a junction ancestor refused; hook stdin filtering (miss exits without git), lock
behaviour, non-lead no-op; bootstrap dry run. CI: ubuntu and
windows, Python 3.11 and the newest release.

## Decisions after review r1

1. Immediate commit and detached push per qualifying edit, as the owner chose; a remote advance is reconciled, never
   rebased.
2. CLI counter churn (codex `[tui]`) is accepted as commits for now; it keeps byte-exact restore and measures the
   noise before any ignore mechanism is built.
3. Member-level reconciliation only; no key-level merge.
4. Residual risk accepted (lead, 2026-12-02): a CLI writing its own config during the milliseconds between the
   re-read and the atomic replace at SessionStart loses that write. Excluding it needs cooperation from each CLI; the
   chance is small (apply runs only when another machine changed the file) and the backup plus the conflict report
   name what was replaced.
5. Threat model (lead, 2026-12-02, after code review r2): the guard and the cycle defend against accidental leaks and
   data loss by the lead, the peers and the CLIs, including misconfiguration (a junction or alias in a configured
   path is resolved and checked). They do not defend against a local adversary who can already write the
   workspace's git directories or hooks (hardlinked or replaced hook files, planted links): such a user can push
   anything without envsync.
6. Residual risks accepted after the final check (lead, 2026-12-02): a hand edit saved to a template in the
   milliseconds between the hash check and `git add`; a remote whose fetch URL is a private fork of the public push
   URL; a hand-written ignore file that unignores single members inside a synced live directory. Each needs a rare
   manual setup or a sub-second race; the lead's review of `git status` covers them.
7. Residual risk accepted: the lead can still type an unknown private name into a public rule file, and the hook
   publishes it at once. Mitigations: the rule files forbid it, the known names are `[private]` values the guard
   blocks, and every out-of-tree file with free prose is in the private store.
