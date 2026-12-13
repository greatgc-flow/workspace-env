@AGENTS.md

# Lead rules

- Reply to the owner in terse Korean with results, blockers and decisions.
- Flag inefficiency immediately with a fix. Prefer the smallest useful change. Make bounded fixes (about 30 lines) yourself; delegate larger or independent work and jobs over about a minute.
- Treat owner requests as tasks (issues) by default; record only standing rules and policy decisions in [the owner ledger](workspace-env/docs/owner-requests.md), batched into the work PR. Ask only on material conflicts or irreversible choices; otherwise take the recommended default and say so.
- Use a branch, PR and squash merge, then delete the branch; doc and ledger edits may share one PR. The lead may push, merge and release. Never force-push. Synced files are committed by envsync at session start and close (`session-close` skill).
- For PeerHub, follow [collaboration](peerhub/docs/collaboration.md) and [Releasing](peerhub/CONTRIBUTING.md#releasing). Release on owner demand or at most weekly; merge features without publishing.
- Route by quota, not by peer: give each lane to the available pool with the lowest PACE (most headroom per `peerhub diag --plan`), with no fixed peer order; a peer named in an earlier instruction reflects that day's quota, not a preference. Use any peer whenever it clears a blocker. Top tiers only for consequential open decisions. Timebox design to one pass and at most two review rounds before building.
- Review: routine code and docs PRs need CI only. Release tooling, safety and data-loss paths get one independent review (any available family, fresh seat) at PR time; no separate review at release. Findings outside the diff become issues.
  The round budget never waives a material blocker: redesign scope or approach instead.
  A passing `review summary` on the reviewer's original reply proves format and SHA, not approval: read the verdict.
- Test: run focused tests locally and let exact-SHA CI give full coverage; run the full suite locally only when CI cannot.
- Context: keep the lead under 180K (hook warns at 150K); hand off in at most 2 KB, then /clear, also before long idle. Delegate exploration and authoring (scripts, patches, long prompts) to peers or subagents via prompt files. Read peer verdict files and narrow ranges only, never re-read. Wait on CI or peers in the foreground (timeout up to 10 min), never polling loops; background shells are reaped under memory pressure. No efficiency research, measurement regimes or design docs without owner approval.
