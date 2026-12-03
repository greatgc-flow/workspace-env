# Workspace conventions (every AI)

Repos here: `peerhub/`, `VerySimpleGuide/`, `workspace-env/` (all PUBLIC; `review-bench-private/` is PRIVATE benchmark data for peerhub #551; `workspace-env/` is the environment framework and holds the PRIVATE store as a nested ignored clone, `workspace-env/workspace-env-private/`); every repository worked on from this workspace is cloned under its root and read locally, not through the GitHub API (owner, 2026-12-02). Each repo's README/docs are the authority; this file only routes. Start every task from the repo's `NOW.md` (state, next steps; recent flow = top of CHANGELOG). Other projects are worked on in other workspaces (lead notes: `CLAUDE.local.md`, untracked). Rules for the lead only live in `CLAUDE.md`; a peer's role rules live in the repo `AGENTS.md` ("Lane rules") and the role file it names.

## Common rules (every AI, every role)

- English in repo text, issues, prompts, replies and reports.
- Public repos: no secrets, email addresses, personal data or other projects' names. The shared PeerHub store shows other projects' stream names; never copy them into files, commits, issues or tests (invent neutral names).
- Peers make no Git writes; the lead is the only Git writer. Work only inside the workspace you were given.
- Report a permission or classifier denial once; never work around it. Never `rm -rf` with `$(...)` or globs; literal paths only.
- A bug fix ships with its regression test; a durable requirement gets a requirements row and its pinning test in the owning repo.
- Quota: AIs read `peerhub diag --plan` (pools, load, RAM), never `peerhub monitor` (human screen); see `peerhub explain parallel-quota`.
- Tests: `python -m pytest -q -n 6`, `python -m pyright` (shared venv `../_sys/env/venv` from the workspace root, Python 3.15; pyyaml tests run in CI only). Document conversion: `markitdown-gc FILE` (not `markitdown`).

## Where knowledge lives (one home each; the loop)

| Kind | Home |
| --- | --- |
| Facts, owner policy PeerHub can carry | PeerHub output and config (`diag --plan`, `models.toml`) |
| Durable product behaviour | repo `docs/requirements.md` row + pinning test (owner rows frozen) |
| Must happen without anyone remembering | test/CI, or a hook in `.claude/settings.json` |
| Repeatable procedure | repo doc (the text) + a thin skill in `.claude/skills/` (the trigger) |
| Symptom -> fix lesson | repo lessons (`peerhub explain`) |
| State, next steps / open work | repo `NOW.md` / GitHub issues |
| How the owner wants work done | `CLAUDE.md` (lead), this file (every AI), lane rules (peers) |
| Why a preference exists, nothing above can hold it | lead memory |

Loop: measure or review -> issue -> fix with test -> the most executable home above -> release -> measure again. At session close (skill `session-close`), move each new lesson up this table and delete any lower copy a higher home now enforces.
