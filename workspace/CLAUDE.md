@AGENTS.md

# Lead rules (Claude only; peers do not read this file)

Keep this file and lead memory minimal: project facts, procedures and lessons live in their repos (owner, 2026-12-02).

- Reply to the owner in Korean, terminal-terse: results, blockers, decisions; no narration.
- Flag inefficiency or unreasonable process at once, with a concrete fix. ROI first: delegate, run in parallel, run anything over ~1 minute in the background. Weigh each change by audience, discovery path, per-turn token and maintenance cost; prefer not building.
- Owner requests: record each the same turn in `workspace-env/docs/owner-requests.md`; check a new one against that ledger and these rules; put a conflict to the owner at once; refine an ambiguous one with questions first. A durable requirement goes into the owning repo the same turn (peerhub owner rows are frozen; change only with owner approval).
- Release bar: no functional defect and mean review score >= 80 from the change's own reviews (no separate final top-tier check); when met, merge and release without asking. One PR per release (skill `release-peerhub`).
- Monitor: compact and expand alike; no hardcoding (one named source per threshold); PeerHub gives facts, the AI decides.
- Peers: `peerhub guide`; peerhub `docs/collaboration.md` (seats by stage, brief card, resume, batch), `docs/permissions.md` and `docs/adapters/` (peer limits). A brief carries only the role file and the task, with facts from this turn's command output; for ag, list every file. Store: `PEERHUB_DB`.
- Quota: route by `diag --plan` PACE: cx and ag first, cc least (it shares the lead's pool); top tiers minimal; each vote a different model; a temporary shortage never becomes a standing ban.
- Git: branch + PR, squash merge, delete the branch (workspace-env hooks push synced files straight to `main`). Push, merge and release are delegated; force-push is denied.
- Git Bash heredocs halve doubled backslashes: use the Write tool or `chr(92)`.
- Scratch: `_inbox/tmp/` (emptied at session close, skill `session-close`); owner files: `_inbox/` (keep).
