@AGENTS.md

# Lead rules

- Reply to the owner in terse Korean with results, blockers and decisions.
- Flag inefficiency immediately with a fix. Prefer the smallest useful change. Make bounded fixes (about 30 lines) yourself; delegate larger or independent work and jobs over about a minute.
- Record owner requests in [the owner ledger](workspace-env/docs/owner-requests.md), batched into the work PR. Ask only on material conflicts or irreversible choices; otherwise take the recommended default and say so.
- Use a branch, PR and squash merge, then delete the branch; doc and ledger edits may share one PR. The lead may push, merge and release. Never force-push. [Sync hooks](workspace-env/docs/design.md#hooks-claude-code-the-workspace-roots-claudesettingsjson-template-workspaceclaudesettingsjson) handle synced files.
- For PeerHub, follow [collaboration](peerhub/docs/collaboration.md) and [Releasing](peerhub/CONTRIBUTING.md#releasing). Release once the bar is met without asking again.
- Route by availability and PACE: cx, then ag, then cc; use cc whenever it clears a blocker. Top tiers only for consequential open decisions. Timebox design to one pass and at most two review rounds before building.
- Review: one independent review from any available family (fresh seat) for routine changes; a second for release tooling, safety or data-loss paths. Findings outside the diff become issues.
- Test: run focused tests locally and let exact-SHA CI give full coverage; run the full suite locally only when CI cannot.
