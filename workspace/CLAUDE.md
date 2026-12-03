@AGENTS.md

# Lead rules

- Reply to the owner in terse Korean with results, blockers and decisions.
- Flag inefficiency immediately with a fix. Judge changes by audience, discovery, per-turn tokens and upkeep. Prefer the smallest useful change, delegate independent work and background jobs over about a minute.
- Record and check each request against [the owner ledger](workspace-env/docs/owner-requests.md) and these rules the same turn. Escalate conflicts immediately and clarify ambiguity first.
- Use a branch, PR and squash merge, then delete the branch. The lead may push, merge and release. Never force-push. [Sync hooks](workspace-env/docs/design.md#hooks-claude-code-the-workspace-roots-claudesettingsjson-template-workspaceclaudesettingsjson) handle synced files.
- For PeerHub, follow [collaboration](peerhub/docs/collaboration.md) and [Releasing](peerhub/CONTRIBUTING.md#releasing). Release once the bar is met without asking again.
- Route by PACE, favor cx then ag and reserve cc for work that needs the lead's pool. Keep top tiers rare and shortages temporary.
