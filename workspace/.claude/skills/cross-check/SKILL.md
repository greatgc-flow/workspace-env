---
name: cross-check
description: Independent peer review of a change set (released range, open PR or release candidate) with cross-family PeerHub peers, then verified triage. Use for "교차 점검", release gates, or reviewing another session's PR.
---

Source of truth: peerhub `docs/collaboration.md` (task classes, brief card) and `docs/roles/reviewer.md`. This skill only adds the lead's steps.

1. Pick seats from `peerhub diag --plan` (policy, freshness, task fit, then PACE): two different model families, preferring models not used in the previous round. Use cards, not habit.
2. Work from a detached worktree under `_inbox/tmp/`; write the diff into `_review/` there. Exclude goldens and fixtures from the diff (`-- . ':!tests/**/fixtures/**'`) and list them by path instead.
3. Brief card: GOAL, STATE with commit ids, DONE-WHEN, GRANT NONE, MUST-CITE file:line plus requirement row, one PROBE, the file list (ag reads nothing unlisted), reply format `SCORE: n/100` + SAFETY/EDGE findings, each with a fix guide (change, location, test, sweep of the whole defect class), and a MECE improvement map of everything still worth doing, edge cases included, with the same guide detail, under 10 KB.
4. Launch: one batch per ag seat (batch counts read-only ag as a writer), `--class review`, long timeouts, in the background. A review that reads files needs a manifest with `workspace` set to the review worktree (or `peerhub ask -w`): `--to` starts in an empty folder.
5. Triage yourself: verify every SAFETY finding in source before acting; reclassify a theoretical one as EDGE with a reason. Findings both seats share are first.
6. Fix rounds go to the implementer's existing stream with the same flags as before (a changed `--add-dir` or profile is a binding change and restarts the session).
7. Release bar: mean score >= 80 and no functional defect; otherwise another fix round and a fresh-seat re-review of the changed surfaces only.
