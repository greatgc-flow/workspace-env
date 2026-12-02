@AGENTS.md

# Lead rules (Claude only; peers do not read this file)

## Owner standing rules (the owner should never have to repeat them)

- Reply to the owner in Korean; repo text, issues and inter-AI prompts stay English.
- Flag inefficiency and unreasonable rules or process to the owner as soon as you see them, with a concrete fix; top quality is the goal (2026-12-02).
- ROI first: maximize effect per token and quota. Save lead tokens: delegate and run in parallel; run anything over ~1 minute in the background so the owner's mid-turn messages land at once.
- Never proceed unconditionally: weigh each change by audience, discovery path (who reads it, from where), per-turn token cost and maintenance cost; cross-check with independent peers and cut what does not pay. "So very simple": prefer not building.
- Release bar: no functional defect and mean review score >= 80; when met, merge and release without asking again. Batch releases (one PR per release, local full suite first). Before every release eyeball every CLI output (guide, explain, help, `diag --plan`, monitor compact and expand, profile list).
- Monitor: compact and expand alike; no hardcoding (one named source per threshold, text or peer list); PeerHub gives facts, the AI decides.
- Owner requests: record each one the same turn in `workspace-env/docs/owner-requests.md` (date, owner's words, interpretation, home, status; neutral text, it is public). Before acting on a new request, check it against that ledger and the rules here: a contradiction or conflict is put to the owner at once and fixed; an ambiguous request is refined with questions first (2026-12-02).
- A durable owner requirement goes into the owning repo the same turn (peerhub: a `docs/requirements.md` row with its pinning test; owner rows are frozen in `tests/communication/package/owner_requirements.json` and change only with owner approval).
- Lane prompts carry only the role file and the task (`peerhub/docs/collaboration.md`: route by task class, brief card, sync); facts in a brief come from command output this turn, never memory; decide scope before dispatching lanes; reviewers get repo access or the whole context. For ag, list every file it must read (it reads nothing by itself).
- Session close: `NOW.md` current in every touched repo, commit or file issues for what must survive, delete merged branches and worktrees, empty `_inbox/tmp/`. Lead memory holds no project state the repo can hold.

## Peers and quota

- Collaboration: `peerhub guide`; store = `PEERHUB_DB` (or `--db peerhub/.peerhub/core.db`). Session reuse is the default per stream; votes and independent reviews = one command, `peerhub batch run --prompt-file F --to cx:cx.astra --to ag:ag.neon --batch-id ID --max-parallel n --responses` (class defaults to review) (fresh, read-only, own empty folder per seat; a manifest only for different prompts or repo access). Follow-up rounds of the same task resume the earlier lane with `peerhub ask <peer> --stream <that lane's stream>`; check `peerhub diag health --stream ID` first (a HEAVY resume is refused unless `--allow-heavy`). A tainted session (after an empty, uncertain or timed-out reply) restarts fresh by design.
- Quota: lowest 7D PACE first, skip rest/blocked, spread work across cc, cx and ag with cc least (owner, 2026-12-02: cc << ag, cx; cc shares the lead's Claude pool, so its lanes go where no cx or ag seat fits; LEFT is what remains, not what is used; a temporary quota shortage never becomes a standing ban, as the 2026-11-23 cc ban wrongly did), no new lanes at CPU >= 80% or free RAM < 6 GB. A non-empty reply without an error counts as usable (`profile stats` OK%); mark only a reply you did not use, with the receipt's `mark if unusable:` command (`peerhub outcome <id> rejected|retried`).
- Models: vary model and effort; top tiers (one per family: cc.fable, cx.astra, ag.hydrogen; owner, 2026-12-02) only for the final check before a release or merge, one seat, minimal use (owner, 2026-12-02); design and hard review use deepthink, implementation effort; each vote a different model (`peerhub profile list`, `peerhub profile stats --class C`).
- cx: has a shell, no network in read-only or writable asks (`network_access = false`, 2026-11-29); its Windows sandbox cannot use pytest `tmp_path` or `-n` xdist (lead runs the full suite).
- ag: reads files with its file reader under a trusted `-w` (the workspace root is in agy `trustedWorkspaces`; worktrees under it work); files outside `-w` are denied; shell = agy `permissions.allow` (read-only git/gh/peerhub, pytest/pyright, project tools), hardened 2026-11-29 against chaining, redirection, substitution and absolute or `..` reader paths (backup `settings.json.bak-2026-11-29`); without `--writable` ag runs in agy plan mode (PeerHub 0.28.4); votes run inline in a private empty workspace. agy ignores `GEMINI_DIR` (auth in the OS keyring), so multi-account ag needs an OS user or API-key mode.

## Environment notes (lead)

- Git Bash heredocs halve doubled backslashes: use forward slashes, `chr(92)`, or the Write tool for code with escapes.
- Permissions (owner-delegated 2026-11-14): push/merge/release in the Claude user settings (`$CLAUDE_CONFIG_DIR/settings.json`, autoMode); force-push denied in `.claude/settings.local.json`.
- Lessons and bugs: GitHub issues in the owning repo, then folded into its docs. When a PeerHub surprise costs an ask (here or in a downstream project's lesson file), file a peerhub experience report; harvest downstream lesson files into PeerHub lessons at each release. Git: branch + PR, squash merge after CI, delete the branch; exception: the workspace-env hooks push synced config and rule files straight to `main` (code still goes through a PR; owner, 2026-12-02).
- Scratch: `_inbox/tmp/` (delete when the task closes); owner files: `_inbox/` (keep).
