# workspace-env design

Status: frozen for implementation r3 (2026-12-02). Cross-family review: r1 cx.astra OBJECT (8 SAFETY, all accepted), r2 confirmation 74/100 (five refinements folded in below; one residual risk accepted under Decisions). Audience: the lead AI that runs a workspace, the owner, reviewers.

## Goal

One workspace = a plain folder (the workspace root) plus one git repository, cloned at `<workspace>/workspace-env/`,
that carries the AI environment of that workspace: the rule files the AI CLIs read at the workspace root (`CLAUDE.md`,
`AGENTS.md`, `.claude/`, held as templates), the list of project repositories to clone, and copies of the
out-of-tree configuration the AIs depend on (CLI settings, memory, model profiles). Every change is captured into the
repository at once and every session starts from the repository state, so a new machine or a lost profile is restored
with one command, and every environment change has a history.

The repository is public. It holds the framework (tools, tests, CI, this design), the manifest and the workspace's
neutral rule-file templates only. Everything else lives in the workspace's **private store**, a separate private git repository:
the captured out-of-tree configuration (it carries free prose, project names and trust paths that no pattern guard can
recognise as private) and the private variable values. Machine paths stay in an untracked `local.toml`. A guard can
only catch values it knows, so the design keeps unknown private text out of the public tree by placement, not by
pattern matching.

Non-goals: secrets (auth tokens, keyring entries) are never synced; project repositories keep their own git and are
only listed; no daemon, no file watcher.

## Layout

```text
<workspace>/                       plain folder, not a repository (manifest `workspace`, variable ${WORKSPACE})
  CLAUDE.md, AGENTS.md, .claude/   the rule files the AI CLIs read here: live files of the public entry (templates below)
  CLAUDE.local.md                  untracked here; synced through the private store
  peerhub/, ...                    the [[repo]] clones, each with its own git
  _inbox/tmp/                      scratch
  workspace-env/                   this repository, a clone (the "repository" below; `--root` points at it)
    README.md                      what it is, bootstrap in three commands
    docs/design.md                 this file
    env/manifest.toml              workspace path, repositories to clone, synced entries (paths use ${VAR})
    env/local.example.toml         template for local.toml (variable names, no values)
    workspace/                     templates of the public entries, mirroring the live layout (workspace/CLAUDE.md, ...)
    tools/envsync.py               status | sync | capture | apply | guard | hook <event> (stdlib only, Python >= 3.11)
    tools/git-hooks/               pre-commit, commit-msg, pre-push (guard), installed by bootstrap
    tools/bootstrap.py             clone repositories, create local.toml, install git hooks, first apply
    tests/                         pytest suite
    .github/workflows/ci.yml       pytest on ubuntu and windows, generic guard over every tracked file
    local.toml, .envsync/          untracked and ignored: machine values, sync state, backups, locks, logs
    workspace-env-private/         the private store: a nested clone the repository ignores (path in local.toml):
                                   files/<entry>/..., vars.toml, CLAUDE.local.md
```

Reuse in another workspace: clone a repository holding `tools/`, `tests/` and `.github/` at `<workspace>/<name>/`,
write its own `env/manifest.toml` and `workspace/` templates, run `tools/bootstrap.py`. The tools find their repository
from their own location (or `--root`), never from the current directory, so they carry no workspace-specific value.

## Manifest (`env/manifest.toml`, tracked)

```toml
schema = 1
workspace = ".."                                          # the workspace root, relative to this repository (required)
env_vars = ["HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]   # read from the process environment
public_auto = ["docs/owner-requests.md"]
# repository paths (explicit files and one-level globs, never under workspace/) a hook may commit besides
# public-entry templates; code goes through pull requests

[[repo]]
path = "peerhub"                                          # relative to the workspace root, not to this repository
url = "https://github.com/<owner>/peerhub.git"

[[entry]]
id = "rules-claude-md"
store = "public"                                          # default "private"; one explicit file, template in this repository
live = "${WORKSPACE}/CLAUDE.md"                           # likewise AGENTS.md, .claude/settings.json, the hygiene hook,
                                                          # and every .claude/skills/<name>/SKILL.md, one entry each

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

`workspace` is a relative path to an existing folder that contains this repository (so `".."` for the layout above);
absolute paths, a missing key and the repository itself are refused. `${WORKSPACE}` is that folder.

An entry is a file or a directory (`kind = "dir"`, flat, members selected by `include` globs without path
separators). A **private** entry (the default) keeps its template in the private store (`files/<entry>/`). A
**public** entry (`store = "public"`) is one explicit file (no `kind = "dir"`, no `include`, no glob in `live`) and
keeps its template in this repository at `workspace/<live path relative to the workspace>`, mirroring the live
layout: its live path must start with `${WORKSPACE}` and, by real path, lie outside this repository and the private
store. One template path belongs to one entry. The manifest load refuses: a public directory entry or glob, a live
path listed by two entries (raw or resolved), a `public_auto` pattern that may select `workspace/`, and a public live
path inside this repository or the store. Capture, apply, reconcile, state, backup, placeholders and the guard are
the same for both, except that a public entry never uses `[private]` variables (see Decision 8). A private entry
whose live path is, or contains, a public entry's file is refused (compared by real path). A hardcoded deny list refuses
any entry or directory member matching `auth.json`, `*credentials*`, `*.pem`, `*.key`, `*token*`, `*.sqlite*`,
`history.jsonl`, `settings.local.json`, whatever the manifest says.

Path safety (checked before any read or write): entry ids match `[a-z0-9-]+`; every path is checked **before**
normalisation (a raw `..` segment anywhere is refused), then resolved and checked for containment in its declared root
(live root of the entry, store root, workspace root); the path itself **and every ancestor** up to its root must not be
a symlink, junction or other reparse point; the public tree, the private store and `.envsync/` must not overlap, except that the private store may sit inside the public tree as its own clone that the public repository ignores (owner rule, 2026-12-02: every repository worked on from the workspace is cloned under its root). The containment roots are: the workspace root for `[[repo]]` paths and for a public entry's live path, the live root of the entry for a private one, this repository for a public template (`workspace/...`), the store for a private template. The workspace must contain this repository and carry no `.git` marker (file or directory) itself: gate, bootstrap and apply all refuse otherwise, so an outer checkout can never receive rendered private files. The private store destination itself must be ignored by this repository (`check-ignore` on the directory, with and without a trailing slash, never on a child path), also before it is cloned. An unreadable
or missing entry directory is an error for that entry, never a set of member deletions.

## Variables (`local.toml`, untracked)

```toml
include = []                       # optional: more var files, e.g. vars.toml in the private store
[vars]                             # machine values; WORKSPACE (the workspace root) and env_vars are added automatically
CLAUDE_PROJECT_SLUG = "..."
[private]                          # strings that must never appear in a public commit
PROJ_A = "..."
```

A `[private]` value must be a single line: a value containing CR or LF is refused at load (the message names the
key only), so the guard's line scan is complete.

Resolution: `WORKSPACE` = the manifest's workspace folder; then `env_vars` from the environment; then `[vars]`, `[private]` and included files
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
- generic raw local paths: a drive letter followed by a separator, a UNC share (also with doubled backslashes, as in JSON text), an MSYS drive path under its Users
  folder, a home folder under a Unix-style home root (with or without a trailing part).

The guard has no exemptions (the former `[guard] allow` list is gone and a manifest that still has one is refused):
every match is a finding, and documentation describes path shapes in words. `[private]` values are single-line (see
Variables), so the line scan finds every one of them.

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

## Hooks (Claude Code, the workspace root's `.claude/settings.json`, template `workspace/.claude/settings.json`)

All hook commands use `$CLAUDE_PROJECT_DIR`, never an absolute path (`python "$CLAUDE_PROJECT_DIR/workspace-env/tools/envsync.py"
hook <event>`), and exit 0 on every failure (they report, they never block the session). envsync finds its repository
from `__file__` (or `--root`), never from the cwd. They act only in a lead session (see Peers); otherwise they exit
before any git or file operation.

The synced workspace template opts out of Claude.ai connectors and sets an empty MCP allowlist. The workspace policy
test pins model-visible skills and preserves the owner's built-in slash commands for #14 R6 and ledger row 93.
The PR checklist tracks the effective MCP inventory, paired `/context` readings and required actions. [L01 policy and checklist](design/improvement-loop.md#l01-policy).

| Event | Action | Cost |
| --- | --- | --- |
| SessionStart | fetch both repositories (10 s timeout; offline is fine), fast-forward each one that has no unpushed commits, then `sync`; print one line per applied, captured or conflicting entry; print nothing when clean | < 2 s |
| PostToolUse `Write\|Edit\|MultiEdit` | read `tool_input.file_path` from stdin; a file maps to an entry by its live path (a public entry's file, a private file entry, or a member of a private directory entry), else to `public_auto` by its repository path, else it is a miss (exit at once); a hit runs the same cycle as Stop for that entry or file only | ~0.1 s on a miss |
| Stop | the cycle below for every entry and `public_auto` path | < 2 s plus background push |

The public repository's cycle also reconciles the public entries (capture of a live rule file writes its template under
`workspace/`, committed like a `public_auto` file: straight to `main`; owner rule 2026-12-02, synced config and rule
files go to `main`, code through a pull request). The automatic public push allow-list is `public_auto` plus the
public entries' template files (the template-path to entry map); any other path in an outgoing commit stops it. A
pending public capture is staged only when its entry is in the current scope and reconciled without conflict, error
or refusal.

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
hooks require a positive lead signal before any pull, sync, commit or push: the hook input's `cwd` resolves (real
path, case-normalised) to the workspace root itself (not this repository, not a subfolder), this repository's `.git` is
a directory (not a linked worktree), the workspace root lies in no git checkout (no `.git` file or folder at the
root or in any parent folder: it is a plain folder), the session is interactive (`CLAUDE_CODE_ENTRYPOINT=cli`; a headless `claude -p`
peer reports another entrypoint), and `ENVSYNC_DISABLE` is not set. Before the hooks are enabled, a cc peer ask with `-w` set to the
workspace root and to a worktree must show the hooks exiting without a write (adoption test). Lanes keep running in
their own worktree or folder, never the workspace root.

## Shared workspace tools

In this workspace, use the shared Python 3.15 environment at `../_sys/env/venv` from the workspace root.
For the standard local test and type-check run, use `python -m pytest -q -n 6` and `python -m pyright`.
Run PyYAML-dependent tests in CI only. See each repo's docs for its test scope.
If a Git Bash heredoc halves doubled backslashes, use the file editor or construct them with `chr(92)`.

## Session close

Keep each touched repo's `NOW.md` current and under 30 lines. Persist remaining work in its repo or issue.
Remove your worktrees and merged branches (local and remote). Leave other sessions' checkouts alone.
Remove only your own scratch in `_inbox/tmp/` using literal paths. Keep owner files in `_inbox/`.
Promote lessons using the workspace knowledge-placement table and delete superseded copies.
Supply one English paste-ready handoff prompt only when another session must act differently.
If cleanup needs verification, run `python .claude/hooks/session_hygiene.py` from the workspace root and check for your leftovers.

For a tracked deployment, the session-close audit takes a reviewed JSON receipt with `revision` and `deployed_at`,
and a local JSON observation with `revision`, `started_at`, `ended_at` and a text `outcome`. Use ISO 8601 timestamps
with UTC offsets. Supply the closing task's transcript, using `--since-line` when the task started partway through
that transcript. The revisions must match and the task must start after deployment.
Keep the issue open while the audit reports pending. For a measured follow-up, use the recorded usage and outcome
to decide whether to close the issue or analyze a regression. [Improvement-loop evidence rules](design/improvement-loop.md#measurement-and-cost).

## Private store

Required for entries: `local.toml` sets `private_store` (path of the clone) and `private_remote` (its owner-approved
URL). Templates live in `files/<entry>/`; the hooks commit and push there with the same lock and cycle. It is also the
home for text private as a whole (a `CLAUDE.local.md` with other projects' paths, an entry like any other) and for
`vars.toml` holding the `[private]` values, so a new machine needs only the two clones and a short `local.toml`.
Without a private store, private entries are skipped with one notice and only the public entries sync. The store is
cloned at `<workspace>/workspace-env/workspace-env-private/` (nested, ignored by this repository's `.gitignore`).

## Bootstrap (`tools/bootstrap.py`)

From nothing: make the workspace folder, `git clone <url> <workspace>/workspace-env`, run `tools/bootstrap.py` from it.

1. Clone every `[[repo]]` that is missing into the workspace root, and the private store (never touches an existing
   checkout; destinations pass the path checks against the workspace root). The first load of `local.toml` tolerates an
   include that lives in the store (not cloned yet) and a nested store destination that does not exist yet, which is
   validated against this repository's ignore rules instead; after the clone `local.toml` is loaded strictly (a missing
   include fails closed) and the store must be a separate checkout.
2. Create `local.toml` (in this repository) from `env/local.example.toml` if missing; list undefined variables and stop
   until they are filled.
3. Install the git `pre-commit`, `commit-msg` and `pre-push` hooks in both repositories (guard, local mode).
4. `envsync status`, then `envsync apply` only with `--apply` (dry run by default): every entry, so the public ones
   render the root rule files (`CLAUDE.md`, `AGENTS.md`, `.claude/`) into the workspace root.

## First adoption in this workspace

Before the first push: scrub tracked text of raw local paths and other projects' names (the rule-file templates under
`workspace/`, hook commands, skills, `.claude/settings.json`; machine-only permissions move to
`.claude/settings.local.json`, private notes to a `CLAUDE.local.md` in the private store), run the local guard over
everything and over the history, then push. Move an existing workspace's rule files into `workspace/` (content
unchanged; a raw local path becomes a `${VAR}` placeholder at capture), clone the repository at
`<workspace>/workspace-env/`, create the private repository, capture the five out-of-tree entries into it, inspect the
templates by eye, commit and push them. Run the peer adoption test, then enable the hooks.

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
behaviour, non-lead no-op; bootstrap dry run. Layout (`tests/test_layout.py`): workspace path validation, clone targets
in the workspace root, public entry capture -> guarded commit -> push -> apply round trip, a public entry inside the
repository refused, the lead gate true only at the workspace root, PostToolUse on a root rule file, a `[private]`
value in a public entry's live file refused without naming it. Refusals at load (`tests/test_layout_safety.py`): a
public directory entry or glob, a path listed by two entries, a `public_auto` pattern that may select `workspace/`,
a public live path inside the repository or the store, a `[guard]` table, a multi-line `[private]` value, a workspace
root inside a git checkout, at the root or in a parent folder (gate, load, bootstrap, apply), a `public_auto` pattern
that matches `workspace/` in any case the runtime matcher treats as equal, an unignored store destination before cloning (including
the reviewer's child-only ignore rule); a junction into a public file; the guard without exemptions (prefix, comma,
space, UNC, bare home inputs); pending public captures (both-changed, unrelated PostToolUse, overlapping entries);
cold bootstrap with the nested store. CI: ubuntu and
windows, Python 3.11 and the newest release. The CI pytest step explicitly collects both `tests` and
`workspace/.claude/hooks`.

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
8. Layout (owner, 2026-12-02, `docs/owner-requests.md` row 14): the repository is no longer the workspace root. The
   workspace root is a plain folder, this repository a clone at `<workspace>/workspace-env/` (manifest `workspace`),
   the private store a nested ignored clone inside it. The root rule files are public entries (`store = "public"`,
   templates under `workspace/`) instead of `public_auto` paths, so they are rendered from templates and guarded like any
   public file; one layout only, the old one (repository = workspace root) is not supported. A public entry
   substitutes only `env_vars`, `WORKSPACE` and `[vars]`, never `[private]` (a placeholder name could itself name a
   private project, and public text must carry no trace of a private value). A known `[private]` value in a public
   entry's live file stops that whole entry with status `refused`: nothing is captured, applied or committed, and the
   report names the file but neither the value nor the variable. The guard keeps blocking the value in every public
   file. A template that names a `[private]` variable fails to render for a public entry.
9. Public-entry boundaries (review of the layout change, 2026-12-02): a private entry is compared with public files by
   real path; the hooks stage a pending public capture only for an entry in the current scope that reconciled without
   conflict, error or refusal (the member-selection form of these rules was replaced by Decision 10). Out of scope on purpose: an interactive `cli` session at the workspace root is a lead by definition (it
   is the owner's own session), so the gate does not try to tell it from a peer launched there; the peer adoption test
   (a PeerHub cc peer reports entrypoint `sdk-cli` and is refused) is the check that peers are never started that way.
10. Approach change (lead, 2026-12-02, after a second SAFETY objection on the same mechanisms): the first round fixed
   member selection (directory entries with nested globs), staging attribution and the guard's allow-list one case at a
   time, and the confirmation review found the next case in each. Patching a mechanism whose shape invites the bug was
   replaced by removing the shape: (a) public entries are explicit single files, so there is no member selection to
   escape (no traversal into the repository or the store, no glob) and one template path maps to one entry, which makes
   attribution and the push allow-list a plain map lookup; the manifest load refuses everything that would reintroduce
   the shape (see Manifest); (b) the guard has no exemption list, documentation describes path shapes in words, and a
   path match is always a finding; (c) `[private]` values are single-line, so a line scan is complete and there is no
   multi-line matching; (d) the private store destination itself must be ignored, asked about the directory and never a
   child; (e) a workspace root inside a git checkout (a `.git` file or folder at the root or in any parent folder, found the
   way git finds a checkout, without starting git) is refused by every command, so no checkout can receive rendered
   private files as untracked files; the `public_auto` overlap check compares with the same case rule as runtime
   matching, and the guard also finds a share path whose backslashes are doubled (JSON text). The real-path comparisons, the rule that a conflict stops its entry and the cold-bootstrap
   order (clone, then strict load, then the separate-checkout check) stay. A real peer launch through the envsync hook
   is the lead's manual adoption check after migration, not a test.

## Working-environment improvement loop

[Design and test-first implementation plan for owner ledger row 89](design/improvement-loop.md).

Before closing #7 after a split, export the source and designated destination issues. Run the acceptance-transfer check for ledger rows 71 and 88.

```sh
python tools/check_issue_transfer.py --source issue-7.md --issue-14 issue-14.md --issue-19 issue-19.md
```

Supply a tracked pytest file with `--tests-14 FILE` or `--tests-19 FILE` when it covers a destination criterion by test name. Repeat the option for additional files. Close #7 only after the command succeeds and review confirms the transferred criteria.
