# Owner requests

The ledger of the workspace owner's requests: what was asked, how it was read, where it is enforced, and its state.
The lead records each request the same turn and checks every new request against this ledger and the rule files;
a contradiction or conflict goes back to the owner at once, an ambiguous request is refined with questions first.
Public file: neutral wording only (no local paths, private project names or personal data); the owner's words are
translated to English. Older standing rules live in `CLAUDE.md` and `AGENTS.md` and are not repeated here.

Status: `active` (in force), `done` (one-off, finished), `superseded by #n`.

| # | Date | Owner's words (translated) | Interpretation | Home (where enforced) | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | 2026-12-02 | Build the environment loop system first, then produce results with it. | Order of work: workspace-env before other results. | this ledger | active |
| 2 | 2026-12-02 | A public repo for the workspace environment, designed as a reusable framework: manifest, untracked local values, capture and apply with `${VAR}`, per-entry hashes, stop on both-sides-changed, backups, a leak guard, bootstrap, tests, CI. Sync the CLI settings, the lead memory, the model profiles, the codex config (never auth) and the agy settings. Immediate commit and push from hooks; pull and apply at session start. The public repo holds only the framework and neutral text; specifics live in the workspace's own git, private if needed. | Out-of-tree configs go to a private store repo (they hold free prose no guard can classify); the public repo holds framework, manifest and neutral rule files. | `docs/design.md` | active |
| 3 | 2026-12-02 | Hook pushes vs the branch + PR rule (asked by the lead). | Hooks push synced config and rule files straight to `main`; code goes through a PR. | `CLAUDE.md` (Git line), `docs/design.md` | active |
| 4 | 2026-12-02 | Read `peerhub guide` before proceeding. | Read the guide before PeerHub work in a session. | done this session; `CLAUDE.md` Peers section | done |
| 5 | 2026-12-02 | Use top-tier models (fable and the like) minimally, for final checks. | Top tiers only for the final check before a release or merge, one seat; design and hard review use deepthink. | `CLAUDE.md` (Models line) | active (supersedes the earlier "tops for design and hard review") |
| 6 | 2026-12-02 | Absorb each AI CLI's peculiarities in its adapter as far as possible, and keep the adapter interface as common as possible. | Shared PeerHub code names no provider; a ratchet test stops new provider branches outside adapters. | peerhub `R-adapter-boundary` (0.30.3) | active |
| 7 | 2026-12-02 | Rounding only in the view layer. | Wording kept as the extended row (owner chose it): facts keep provider precision; decisions use unrounded values; exhaustion means an observed zero reserve. | peerhub `R-view-only-rounding` (0.30.2) | active |
| 8 | 2026-12-02 | Manage the owner's requests as a document; when a later request contradicts or conflicts with an earlier one, confirm with the owner at once and correct it; when one is ambiguous, refine it with questions before proceeding. | This ledger plus the check before acting. | `CLAUDE.md` (Owner requests line), this file | active |
| 9 | 2026-12-02 | Delete the lead memory files that duplicate the rule files. | Four memory files and their index lines removed. | lead memory | done |
| 10 | 2026-12-02 | Keep the ledger in the public workspace repo. | This file, neutral wording. | this file | active |
| 11 | 2026-12-02 | Clone every target repository into the workspace and work there (saves tokens). | Scope confirmed by the owner: every repository read or changed from this workspace is cloned under the workspace root, listed in the manifest and ignored by the workspace repo; files are read locally, not through the GitHub API. Projects owned by other workspaces stay there. | `AGENTS.md`, `env/manifest.toml` | active |
| 12 | 2026-12-02 | The cx quota reset again; does a reset coupon keep the scheduled date? Review and improve so the AI and the user know coupon facts and reset times exactly. | Answered from the store (a used coupon restarts the window; the 2026-12-02 restart was not a coupon). Improvement: reset credits and early-restart facts in the plan, bare diag and both monitor views. | peerhub issue (reset credits and early restarts) | active |
