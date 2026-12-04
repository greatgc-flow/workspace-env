# Working-environment improvement loop

Build one change, measure it, review the result, analyze one cause, improve it with a regression test, verify the deployed change and measure the next comparable task. Keep the tracking issue open through that last measurement. Row 89 assigns the PR to cross-family review. Row 93 requires enforced workspace trimming and a measured before/after. [Ledger row 89](../owner-requests.md#owner-requests) (`docs/owner-requests.md:100`), row 93 (`git show origin/main:docs/owner-requests.md`), #14 R6.

## What runs and when

The entries below are proposed implementation requirements. The existing entry points are pytest and the generic guard in CI, the transcript audit helper, and the lead’s session-close procedure. The design index is the maintainer’s discovery path. Ordinary turns need no additional prompt, catalog entry, process or network read. Sources include `.github/workflows/ci.yml:3–23`, `workspace/.claude/skills/cross-check/scripts/audit.py` and `workspace/AGENTS.md:12–26`. [Session close](../design.md#session-close).

| Stage | Trigger and input | Automatic check | Action owner and exit |
| --- | --- | --- | --- |
| Build | An issue identifies a failure and a target. | Reproduce the failure with the issue’s named test. | Implementer records the red assertion and candidate revision. |
| Measure | Before changing a setting, then on a clean candidate launch. | Run the existing audit on the selected session. Run the same required action probes on each launch. | Lead records paired readings and the observed actions in the PR. |
| Review | A PR contains the candidate and evidence. | CI runs the policy test, affected regressions and generic guard. | Cross-family reviewer checks the evidence at the candidate revision and records a verdict. |
| Analyze | A metric regresses or a probe fails. | Replay the triggering input against base and candidate. | Analyst links the reproducing case and suspected cause to its owning issue. |
| Improve | The issue has a reproducible red assertion. | Rerun that assertion after the smallest change to its owner. | Implementer supplies the green result and requests review of the changed revision. |
| Verify | Reviewed revision is deployed. | Run the same policy and action probes against the restored template and effective workspace. | Lead records deployment time and revision. Failed probes return to Analyze. |
| Measure again | Next comparable task closes. | The session-close audit checks that the observation belongs to the deployed revision and starts after deployment (L06). | Lead records the result. A regression returns to Analyze. Missing evidence leaves the issue open for the next close. |

### Measurement and cost

- **Fixed cost.** Record loaded MCP schema, instruction and skill-list tokens separately from deferred listings. #11 reports 7.9k loaded MCP and 1.3k instruction tokens in one profile. #18 reports about 0.6k connector instructions in another. Match workspace, client, model and scope. Actual savings here are **UNVERIFIABLE** until L01’s paired run. Sources: #11 Root causes 1, #18 Environment.
- **Work completed.** For the first change, record accepted outcome, required actions and call count on the next comparable task. That observation can expose a regression. For a savings claim use disjoint closure windows with ≥20 comparable finished tasks and ≥80% usage coverage each. Include calls on rejected work and retries in calls per accepted task. Target ≤90% of baseline, flag >25% input growth or >5 percentage-point acceptance loss. Leave incomplete totals unknown. Sources: #8 Prevention 6, `docs/design/intake-2026-12-04.md:54–60`.
- **Cost of the loop.** Count added prompt bytes and model wakes on ordinary turns (target zero), audit invocations per tracked close (target one), and verified deployments still missing a fresh observation. Use hook stdout, session notifications and issue/PR receipts respectively. Time the close audit and count maintainer interventions per trial. #14 reports 14 scheduled fires and 12k characters in one session. Those are observed characters, not token savings. Sources: #14 Measurements and R4, #8 Prevention 3,5.
- **Public evidence.** Record the row 93 PR pair on a clean workspace using public templates and a neutral fixture task. Include category totals, version, scope and action outcomes. Keep private transcripts and raw diagnostic output local. #19’s public benchmark accepts only allowlisted public metadata and synthetic aggregates (#19 acceptance 4).

## Ordered TDD slices

Each slice has one failing assertion at one entry point. The test named in each row is part of the touch set. L02 is optional and listed last. The wider issue experiments remain with their trackers.

| Order / ID | First red test and assertion | Minimal implementation and other files |
| --- | --- | --- |
| 1 · L01 | `tests/test_workspace_policy.py::test_workspace_template_disables_unused_inventory`. Assert the template’s projection onto the pinned connector and unused-skill keys equals the approved fixture. | Set the mismatching keys in `workspace/.claude/settings.json`. Put the pinned list and expected values in the test. Complete the PR measurement below. #14 R6, ledger row 93. |
| 2 · L03 | `tests/test_issue_transfer.py::test_missing_acceptance_id_blocks_close`. Drop one required ID from its destination fixture and assert the pre-close command exits nonzero. | Add `tools/check_issue_transfer.py` with the exact-ID coverage rule below. Run on demand when consolidating an issue. #7 Acceptance, ledger rows 71 and 88. |
| 3 · L04 (implemented) | `tests/test_ci_collection.py::test_ci_collects_hidden_hook_tests`. Assert the active pytest step’s argument list includes `workspace/.claude/hooks`. | Change that step in `.github/workflows/ci.yml` to `python -m pytest -q tests workspace/.claude/hooks`. Source: `.github/workflows/ci.yml:20–23`. |
| 4 · L05 (implemented) | `workspace/.claude/hooks/test_context_budget.py::test_stop_message_and_cooldown`. Replace line 73’s `assert run_hook(assistant(220_000)) is None` with `assert "stop budget (220,000 tokens)" in run_hook(assistant(220_000))` after the 219,999 warning. | In `workspace/.claude/hooks/context_budget.py` let a first stop-band crossing bypass the growth cooldown in the existing transaction. Move the later repeat input at line 77 to 240,000, exactly 20,000 after the new stop. #11, `context_budget.py:40–72`. |
| 5 · L06 (implemented) | `tests/test_followup_audit.py::test_predeployment_observation_keeps_followup_open`. Supply an observation for the deployed revision that began before deployment. Assert the close audit reports the follow-up pending. | Add a narrow `--follow-up` mode to `workspace/.claude/skills/cross-check/scripts/audit.py`. Compare the supplied observation with the deployment receipt. Invoke it for a tracked trial from `workspace/.claude/skills/session-close/SKILL.md`. #8 Done-when, ledger row 89. |
| Later · L02 | `tests/test_followup_audit.py::test_incomparable_context_pair_is_inconclusive`. Change only the client version between two fixture readings. Assert the comparison is inconclusive. | Add optional pair comparison to the existing audit helper only after a second PR needs the same manual comparison. #11 Acceptance. |

**L01 fixture.** Pin expected values independently of the candidate file. Read the real workspace template as the test input. The expected fixture requires `disableClaudeAiConnectors=true`, `enableArtifact=false` and `off` for every reviewed unused built-in. Pin the following initial inventory as literal identifiers in the test fixture. Preserve explicit access to `code-review` and `update-config`, which have recorded invocations. If a required-action probe identifies an indirect dependency, correct its classification in the same reviewed PR. A missing key fails the same equality assertion. Sources: `workspace/.claude/settings.json:48–86`, #14 R6, #18 Environment and Applied now.

| Fixture group | Required values |
| --- | --- |
| Current off entries | `dataviz`, `claude-in-chrome`, `run`, `plugin-authoring`, `workflow-authoring`, `claude-api` each map to `off`. |
| Bundled skill namespace | Pin each of `artifact-emulator`, `built-in-browser`, `chrome-browser`, `computer-use`, `deep-research`, `docs`, `docx`, `google-workspace`, `import-memory`, `morning`, `pdf`, `pptx`, `skill-creator`, `xlsx` with the literal `anthropic-skills:` prefix and value `off`. |
| Unused entries currently explicit-only | Pin `keybindings-help`, `claude-approvals`, `schedule`, `loop`, `init`, `security-review`, `statusline-setup`, `fewer-permission-prompts`, `ship-local`, `steward` and `simplify` as `off`. |

The fixture groups are proposed classifications using the workspace template and reported usage. Checking the identifiers literally also detects a removed override (`workspace/.claude/settings.json:52–86`, #14 R6, #18 Environment).

**L01 status.** The template policy and its regression test are implemented. PR measurement remains open for #14 R6 and ledger row 93.

### L01 PR checklist

- [ ] Launch the pre-change revision in a clean workspace and record `/context` and required-action outcomes.
- [ ] Sync the candidate template, restart under the same conditions, and repeat `/context` and the required actions. Confirm unused connector instructions are gone and required routes work.
- [ ] Record the candidate revision, client version, scope, before, after and delta for each category, and required-action outcomes in the PR. If managed settings hide the effect, record the override and leave R6 open.

### L06 input

The lead supplies the reviewed deployment revision and time from the PR, the observed revision, task interval and outcome from the closing session, and the existing transcript input. Missing or mismatched evidence leaves the follow-up pending. A fresh observation with recorded usage returns the measurement for the lead’s decision. Keep the deployment receipt in the existing issue and the private task evidence local. The comparison is read-only. See #8 Done-when and the [session-close procedure](../design.md#session-close).

## Issue ownership and the closure check

All eight issue bodies and comments were available for this revision. Citations refer to the numbered issue and its section. The source exports are review inputs. The dispositions below are proposed.

| Issue | Action | Acceptance owner |
| --- | --- | --- |
| #6 | Keep | Release-specific trial: first call below 44k, fewer than 150 calls, peak below 150k and zero compactions. Preserve the handoff-size and bounded-read proposals here. #6 Prevention, Acceptance and comments. |
| #7 | Split, then close after L03 passes | Transfer hook and output budgets to #19 and fixed discovery cost to #14 R6. Preserve file briefs, quiet CLI output, wake batching and project-owned fixes by linking the #7 Fixes table to their existing owners. #7 Fixes 1–10 and Acceptance. |
| #8 | Keep | Own restored helpers, matched-task cost, refetch, frozen runs, terminal receipts and handoff recovery. #8 Prevention 1–6 and Done-when. |
| #11 | Keep | Own clean launch/resume, compaction refill, warning transitions and required capabilities. The ≥8k loaded-token target belongs to its measured high-load profile. #11 Acceptance checks and Applied. |
| #14 | Keep | Own R1–R7, including row 93’s workspace policy. Link R2/R4 enforcement to #18, handoff measurement to #8/#11 and output measurement to #19. #14 Prevention, ledger row 93. |
| #15 | Keep | Own two-hour intake, restart, per-source cursors, successful empty inventories, failed-read recovery and the pre-TDD gate. #15 Fix guide and Acceptance test. |
| #18 | Keep | Own packaging and reinstalling the user-tested guard, the fourth-poll denial and prompt reset. Verify effective connector state after a fresh launch. #18 Applied now, Still open and comment. |
| #19 | Keep | Own nested bindings, rollback, scoped deduplication, the 512-byte diagnostic limit, paired measurements and safe public export. #19 acceptance 1–4. |

**Proposed acceptance IDs for #7.** Attach the IDs to the source criteria before transfer. Pin this complete source inventory and its destination assignments in the checker. Use neutral issue-text fixtures for its test. These IDs decompose the three existing Acceptance bullets (#7 Acceptance).

| ID | Criterion | Destination |
| --- | --- | --- |
| `I7_A1` | Zero routine per-prompt hook text. | #19 |
| `I7_A2` | Zero clean-start failure lines. | #19 |
| `I7_A3` | Commands over 1,500 characters below 2% in comparable work. | #19 |
| `I7_A4` | Results over 3,000 characters below 2% in comparable work. | #19 |
| `I7_A5` | Measured fixed-overhead reduction from unused MCP and skill listings. | #14 R6 |

**Pre-close rule.** Read a fresh source export and its designated destination issues. Compare each source ID to exact tokens in the designated destination’s acceptance section or a tracked pytest function name. For example, `test_I7_A3_command_rate` covers `I7_A3`; `I7_A30` does not. A destination must carry the criterion with the ID. The reviewer checks its meaning. The script reports missing IDs and exits nonzero.

An unreadable source, an empty inventory, or an unlabelled new source criterion blocks closure. Treat the pinned inventory as a floor and include every additional source ID. The lead uses the command’s successful exit as the prerequisite for closing the source, including split sources. Its inputs are explicit, so testing needs neither GitHub nor the private export directory. Sources: #7 Acceptance, `docs/owner-requests.md:82,99`.

**L03 status.** The pre-close command and regression test are implemented. Add the IDs to fresh exports and run the command before closing #7. Record qualifying criteria in the designated acceptance sections, including an acceptance entry under #14 for R6. For a new source ID, include `destination #14` or `destination #19` in its source list item.

## Applied defaults, owner may override

| Decision | Applied default | Reason |
| --- | --- | --- |
| Pilot cohort | Routine single-PR workspace maintenance, matched on task class, client, model and permissions. Start a fresh window after deployment. | Task closure provides an acceptance denominator (#8 Prevention 6). |
| Required actions | Bounded shell/read, authorized edit, denied write, prompt capture, sync, cross-check and session-close/resume. Exercise direct and alias-based skill access. | Indirect dependencies can survive usage filtering only if exercised (#19 acceptance 1). |
| Scheduler | The lead owns the existing two-hour intake cadence and resumes it once at session start after checking for an existing job. Record the check in the existing handoff. | #15 permits an owned restart procedure. #14 R4 reports duplicate session jobs. |
| Stop behavior | Advisory at the next safe boundary. Warn at 150k and checkpoint on stage change or by the earlier of 200k and half the known window. Preserve the 220k stop reminder. | The lead can reconcile pending effects before clearing (#8 Prevention 4, #11 Root causes 4, #14 R7). |

**Mechanism budget.** The initial loop uses existing issue/PR state, tests, CI and the audit entry point. The sole new standalone command is the pre-close check. It runs once per proposed consolidation and consumes no ordinary-turn context. The L06 audit runs only at close for a tracked deployment. No recurring poll or new background hook is required for row 89.

| Deferred mechanism | Reconsider when | Smallest next decision |
| --- | --- | --- |
| SQLite intake queue | #15’s restart fixture demonstrates lost or duplicate work using a single persisted per-source inventory. | Try atomic replacement of that inventory first. Add transactions only for demonstrated concurrent writers. |
| OS scheduler | A due two-hour interval is missed despite the owned restart procedure. | Record missed intervals and setup/maintenance minutes. Trial one named job under #15 and compare its upkeep with manual recovery. |
| General loop CLI | Two existing callers need the same measured comparison and duplicate maintenance is observed. | Share the comparison inside the audit helper first. |
| Watcher, launch/receipt and wide comparison gates | A relevant issue’s fixture reproduces a stale receipt, extra wake, lost route or unsupported savings claim. | Keep separate red assertions with #8, #11, #18 or #19. Start with the reproduced failure. |

The broader intake and delivery work remains assigned to its issue. Its scheduler installation, restore, receipt, cohort and verification checks each need their own red case when activated. Row 89 does not require implementing those systems to verify the first improvement. Sources: #8 Prevention, #15 Acceptance test, #19 acceptance 1–4, `docs/owner-requests.md:94–95,100`.

## Branch decisions

The branch table uses local tracking refs and the exported PR inventory. For each branch the evidence is `git branch -r`, `git cherry origin/main origin/<branch>` and `git log origin/main..origin/<branch> --oneline`. Compare its tip tree to its integration commit on main with `git diff --stat`. Check the current remote tip and dependents before carrying out a deletion.

| Branch under origin | State | Action | Evidence |
| --- | --- | --- | --- |
| chore/eol-lf | Contained | Delete | PR #10, equivalent patch and tree. |
| chore/lean-sync | Superseded | Delete | PR #9, two distinct patch IDs but identical combined tree. |
| config/trim-context | Contained | Delete | PR #17, equivalent settings patch. Only ledger and ledger-test trees differ. |
| docs/intake-2026-12-04 | Contained | Delete | PR #12, equivalent intake patch. Only the ledger differs. |
| ledger/audit | Contained | Delete | PR #16, equivalent patch and tree. |
| ledger/row-89 | Contained | Delete | PR #20, equivalent patch and tree. |
| ledger/rows-86-87 | Contained | Delete | PR #13, equivalent patch and tree. |
| ledger/rows-90-93 | Contained | Delete | PR #21 appears open in the older export. Current origin/main includes its ledger change, with an equivalent patch and tree. |

PR state source: exported `prs.txt`. Newer integration evidence for #21: `git log -1 origin/main --oneline`, `git cherry origin/main origin/ledger/rows-90-93` and `git diff --stat origin/main origin/ledger/rows-90-93`. The other historical PR heads in the export (#2, #4, #5) are absent from `git branch -r`. `origin/HEAD` aliases main.
