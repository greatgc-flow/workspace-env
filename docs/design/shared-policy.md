# Shared policy in a workspace

Start with the [two-command setup](../../README.md#use-shared-instructions). This guide owns the
requirements, decisions and acceptance plan for one-way distribution. The [environment design](../design.md)
still governs bootstrap, hooks and two-way sync. Neither workflow requires enabling the other.

## Requirements and boundaries

The four-workspace analysis defines C01–C18. Its snapshot ends at W146. The propagation proposal
defines R01–R09 and T01–T32 against repository baseline `b229793`, including W147–148. W numbers
refer to the [owner ledger](../owner-requests.md) and [archive](../owner-requests-archive.md).
The two source studies remain separate records. Their private examples and histories stay outside the bundle.

| Requirement | Acceptance in this design |
| --- | --- |
| R01 Identify repeated needs | A reviewer matches the goal, conditions, failure and exceptions. Count independent incidents once per candidate. |
| R02 Limit scope | Choose workspace, project, route, task cases and event. Keep product procedures and temporary constraints local. |
| R03 Assign ownership | A ledger decision links to one versioned rule, its section, check, revision and predecessors. |
| R04 Propagate | Compare each clone's inventory with enrolled routes. Report installation, input delivery and verification separately. |
| R05 Verify | Reproduce deterministic decisions with positive and negative inputs. Leave authority, meaning and quality to reviewers. |
| R06 Limit context | Include each applicable section once. Measure delivered bytes and retrieve lessons only on demand. |
| R07 Preserve and isolate | Keep originals, project files, approvals, prior evidence and private configuration in place. No policy command publishes changes. |
| R08 Manage change | Pin a local commit, reject stale plans, preserve history, retry safely and allow withdrawal and rollback. |
| R09 Learn | Link the failure and control to one lesson. Revise or retire it with history. |

### What applies to a task

The [working instructions](../working-instructions.md) own the prose. The [catalog](../../shared/catalog.toml)
owns selection and check IDs. This table assigns each need to one rule and separates the mechanical test
from the judgment the operator still makes.

| Needs | Rule and event | Evidence and remaining judgment |
| --- | --- | --- |
| C01 goal, C03 autonomy, C18 approval | phase-boundary / plan | Compare declared phase and execution. Confirm deliverable, limits and holds. Continue independent work. Check target, action, conditions and term for each external transfer, publication, deletion, signature or submission. |
| C02 communication, C04 scheduling | owner-reply / reply | Lead gives the decision, impact, dependencies, estimate and next checkpoint. Choose language and time zone locally, e.g. Korean and KST for the originating user. Respect the recipient's requirements. |
| C05 design, C15 review | evidence-status / finish | Match candidate, required checks, run records and any review. Compare alternatives, exceptions and acceptance criteria before implementation. Explain scores, denominators and omissions. Keep review, integration, release and submission decisions separate. |
| C06 delegation, C07 ownership | single-writer / assign | Compare file, tree and shared writes by working copy. Name an integrator. Check permission to delegate, references, returned evidence and combined behavior. |
| C08 runtime, C09 resources | runtime / start | Lead checks installed tools, permissions, versions, capacity, quota and reset times. Recheck before long work and preserve restart points. |
| C10 context, C11 traceability, C16 handoff | canonical-record / handoff | Check project, path, branch, canonical reference, decisions, saved and pending work, constraints and next action. Update the existing record and give one copyable resume line when needed. |
| C12 preservation, C17 cleanup | preservation / cleanup | Check declared unsaved, unapplied, unsynced, untracked and ignored work, references, tasks, retention and impact. Protect original records, reuse editable copies, preserve uncertain items and verify moved references. |
| C13 consumers, C14 regression | regression-control / regression | Check baseline failure, candidate success and control success. Trace callers, configuration, stored data and generators through the next actual use. Confirm the cause in product tests. |

Higher-priority instructions, actual access, holds and current scoped decisions govern every step.
Resolve conflicts by authority, scope and chronology. Preserve stricter applicable protections and
pause only the affected action when the conflict remains unresolved. W134 supersedes the fixed
ordering in W30 and W131. Temporary discounts, delegation limits, review counts, context limits and
the W147–148 score and staffing rules belong to their original environments or program.
W146 applies across roles. W53 concerns the owner's reply.

Keep source reference, incident identity, context, expected and observed results, exceptions, decision
and target ID in the existing issue. Review counterexamples and supersession before promoting a candidate.
A copied resume line or repeated retry counts once. A serious local failure warrants a local regression
test. A new shared obligation or blocking check needs a decision covering that scope. The grouping helper
accepts reviewed decisions only. It cannot grant authority or infer independent incidents from raw logs.

## How distribution works

A trusted [runner](../../tools/policy.py) reads three regular Git blobs from a local commit. The two
sources above and [lessons](../../shared/lessons.toml) are the entire data bundle. Review runner code,
hooks and CI through the usual repository process. Review text for private names even after the generic
guard and configured private-value scan. Keep raw examples, approval records, host settings and product
lessons with their owners. Review the full commit ID and provenance locally. A digest checks integrity,
and the operator establishes trust in the source.

The [store](../../tools/policy_store.py) uses one activation per clone. This avoids maintaining a
second editable copy in every project. Existing envsync handles live settings and templates, including
its own conflicts. Policy uses its lock and atomic writes without calling reconciliation, force,
bootstrap or remote Git operations. The local manifest supplies inventory even when the selected
policy commit is older. The selected files must already be committed. Working-tree edits do not
change a release.

### Cost and entry points

| Use | Work required |
| --- | --- |
| Try a task | One `brief --source --case common --text` from the clone. No enrollment or receipt. |
| First persistent use | One `install` command with project and cases, then one `brief` per distinct task input. No package install beyond Git and Python 3.11+, project edits, service or per-project copy. |
| More projects | One command per set of identical defaults, repeating `--project`. Each clone keeps its own subscription. |
| Change a project | `install --project` refuses a different setting with `PROJECT_ALREADY_CONFIGURED`. Edit that entry in the private `.envsync/policy/subscription.toml`, run `install`, then regenerate briefs; older final inputs report `MIXED_VERSION`. |
| Refresh | After obtaining a reviewed commit, one `install` per participating clone, zero project edits. Generate fresh briefs for changed inputs. |
| Record coverage | One `observe` per route with the final input and optional evidence, then one `status` for the clone. |

Run from the environment clone. For a new project with implementation and independent review, for example,

```text
python tools/policy.py install --project beta --case A --require unit --route direct:cli:implementer --route delegated:cli:reviewer
python tools/policy.py brief --project beta --route delegated:cli:reviewer --case C --text
python tools/policy.py explain --condition version-mismatch
```

Use workspace-relative folder paths for enrollment and the final folder name as the default project
ID for subsequent queries. Omit the ID when a sole project or working directory identifies it.
Specify a route when there are several. Route components are entry, client and role. Use distinct
client names for different tools. Available roles are `lead`, `implementer`, `reviewer` and `ci`.
The default is `direct:cli:implementer`. On first use, bare `install` saves the environment clone
as an enrolled project. Later enrollments retain it. Starting with explicit `--project` options
enrolls only the named paths. Unenrolled inventory entries remain visible in status.

The private `.envsync/policy/subscription.toml` records explicit projects. The runner appends new
entries and rejects conflicting re-enrollment. Edit existing settings there and reactivate with
`install --commit <full-id>` to retain a specific pin. Use `exclude_reason` for an approved exclusion.
Set project `language`, `timezone`, `reviewers` and `constraints` for context. A dated exception needs
`rule_id`, `target`, `reason`, `ref`, `expires` (ISO date string), `key` and `value`. Only language
and time zone may vary this way. Expired exceptions are ignored with a diagnostic and conflicting
values stop selection. A reviewer count is descriptive. `review_required` requests a review record.

The [selector](../../tools/policy_rules.py) includes COMMON, the union of configured and requested
cases, event hints for the role and the final self-check at finish. Use `common` for a deliberate
general classification. Without a classification, expect `CLASSIFICATION_PENDING`. Use `--budget`
in UTF-8 bytes including the header. An oversized brief is incomplete and retains all required text.
Only use `--known-brief-digest` in a session already holding the matching full text. A reminder
cannot serve as delivery evidence. Keep the local settings printed in the brief appropriate to
the recipient. For an isolated peer, supply the permitted text directly.

At workspace start check the effective root instructions and any direct links after sync. If a link
loads different prose, reconcile the version before claiming delivery. A client opening a project
directly needs its own input. Insert each role's brief once in the final prompt or approved wrapper.
Installation does not modify CLI startup files. Unmarked text loaded elsewhere cannot be detected
automatically. For isolated CI use `check --source --commit <full-id> --require unit` with the event
and evidence options below. Source mode accepts a clean clone without enrollment. It uses the requested
route and checks, rejects known local withdrawals and produces no enrollment proof. When there is no
local withdrawal list, the runner cannot establish whether the release has been withdrawn upstream.
Remote freshness is always unknown. An inaccessible or lost existing subscription needs recovery.

## Verification and status

Use JSON output from `brief` to obtain `text` and `brief_digest`. Keep the exact final input in an
approved private location. For the beta example, run these commands with the same selection as
the delivered brief. Replace the example file names with local inputs.

```text
python tools/policy.py check --project beta --route delegated:cli:reviewer --case C --event finish --evidence report.json --records runs.json
python tools/policy.py observe --project beta --route delegated:cli:reviewer --case C --input task.md --evidence report.json --records runs.json
python tools/policy.py status
```

A minimal report for one required check looks like this. Replace the placeholders with the actual
candidate, digests and run reference. Obtain run records independently from the trusted test system.
Use the selected full brief's digest and the lowercase SHA-256 of the **entire final input file**
as sent, including the task, any byte order mark and original line endings. Compute the latter with
`python -c "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path('task.md').read_bytes()).hexdigest())"`.

```json
{
  "contract": {
    "candidate":"build-id",
    "brief_digest":"digest-from-brief",
    "input_digest":"sha256-of-task-file"
  },
  "report": {"claim":"PASS","checks":[
    {"id":"unit","candidate":"build-id","status":"PASS","evidence":"run-id"}
  ]}
}
```

The matching record shape in the separate runs file is

```json
{
  "run-id":{
    "id":"unit","candidate":"build-id","status":"PASS",
    "brief_digest":"digest-from-brief","input_digest":"sha256-of-task-file"
  }
}
```

The operator establishes the records' authenticity. The runner checks correspondence.
For verification with `observe`, both digests must match in the contract, each trusted run and any
required review. The runner recomputes them from the selection and supplied final file. For required
review, `report.review` references a separate passing record with ID `review`. The project owns `required_checks`.
A justified `NOT_APPLICABLE` needs `allow_na`. Zero applicable checks cannot verify a route.
Use `--require` at enrollment to make verification possible. Missing input, pending review and
accurately reported `NOT_RUN` remain incomplete.

`check` evaluates supplied JSON against applicable rules for the selected role and cases. It does
not execute project commands or inspect the final file. For example, only a lead can evaluate the
assignment check. In report mode, exit 0 can
include a failing result. Read `result`, `reasons` and `checks`. Local `enforce` lists check IDs
such as `status-evidence` to make failures affect exit status. In general, 1 indicates failure
or conflict, 2 invalid input, 3 incomplete or unavailable, and 4 lock or storage trouble.

The [delivery module](../../tools/policy_delivery.py) checks for one version header and the full
matching brief in the supplied input. Without evidence, `observe` records delivery only. It stores
metadata and digests, leaving raw files with the caller. These observations describe the input
provided by the operator. Confirm actual CLI receipt and behavior separately.

`status` uses the latest observation per project, entry, client and role. A failed observation or
pending classification supersedes earlier verification while retaining its history. Installation requires a
present directory and matching activation. Verification also requires successful finish evidence.
Input-bound evidence counts as `verified`; successful retrospective evidence remains accepted and appears separately as `verified_retrospective` with route state `VERIFIED_RETROSPECTIVE` and reason `RETROSPECTIVE_EVIDENCE`.
A retrospective `observe` exits successfully but reports `verified: false` and
`verified_retrospective: true`; the two flags are mutually exclusive. Older verified observations
without an evidence schema are treated as `ASSOCIATION_UNKNOWN` and must be observed again.
A different brief yields `MIXED_VERSION`. Different verified candidates within one project cannot
be combined. Missing enrolled routes stay in the denominator. Approved exclusions appear separately.
An unaccounted manifest path makes the total unknown. Zero targets cannot pass. Compare clones with
`status --commit <full-id>` against the same intended release. Remote freshness stays unknown.

## Activation and recovery

- `python tools/policy.py uninstall [--apply]` removes only this clone's `.envsync/policy/` store under its lock. It
  removes `.envsync/lock` and `.envsync/` when no sync state remains; otherwise it preserves them.

1. Obtain and review the candidate through the permitted Git process. For independent forks retain
   the upstream and local commit references in the existing decision record. Only local source
   objects are supported. `lint --commit <full-id>` validates the bundle with the installed runner.
2. `install` combines read-only planning and locked application, defaulting to local HEAD.
   For separate review, run `plan --commit <full-id>` then
   `apply --commit <full-id> --plan-id <plan-id>` with identical enrollment options.
   `plan` reports changed targets only: prior/proposed selections, affected checks and blocking reasons.
   Changes to the manifest, target presence, subscription, selection or activation invalidate the plan.
   Replan after `STALE_PLAN` or once the lock is free. An unchanged installation returns empty `changed`.
3. The runner preserves digest-addressed snapshots and activation history before replacing
   `active.json`. If interrupted, inspect `status` first. During an update, the previous release
   remains active until the switch.
   - If the first installation stopped after writing history but before creating `active.json`,
     `status` reports `MISSING_POINTER`. Retry only if no installation completed and there was
     no pre-existing `subscription.toml` or subsequent subscription write. Repeat the exact
     `install` with the same commit, enrollment arguments, manifest and project availability.
     A conflicting plan returns `RECOVERY_PENDING`.
   - If a first activation is interrupted after writing history while a subscription already exists,
     retrying the identical plan completes activation. A changed plan returns `RECOVERY_PENDING`.
   - A pending subscription write after the switch reports `RECOVERY_PENDING`. Repeat `install`
     with the same commit and enrollment arguments if the previous settings still match.
   - After a completed installation, `MISSING_POINTER` or `MISSING_SUBSCRIPTION` requires
     restoring the missing file from a verified private backup matching the activation.

   Preserve external edits and investigate discrepancies. On restricted Windows hosts, denied access to
   private state can block local activation. Preserve the files and report the access failure.
4. To withdraw a release, add its full commit ID to the top-level `withdrawn` array in the private
   subscription and activate a reviewed replacement. To undo one activation, use
   `rollback --activation-id <current-id> --digest <current-policy-digest>` from the activation
   result or status. A withdrawn activation still exposes these two fields in status. This preserves
   local settings and restores the preceding release, or deactivates
   the first installation. Stale IDs, modified snapshots and withdrawn rollback destinations block
   recovery. Preserve the discrepancy and investigate before changing state. Recheck affected routes.

## Acceptance and rollout plan

The following map assigns each proposal scenario one primary test or review. It describes coverage
and outstanding field work. Passing a fixture alone cannot establish deployment.

| Stage and dependency | Scenarios and expected evidence |
| --- | --- |
| 0. Confirm scope and schema | [Rules](../../tests/test_policy_rules.py) T01 deduplicate incidents, T02 suppress obsolete priority, T03 separate role and program limits, T04 retain local regression without a global gate. Reviewers own these scope decisions. T05 reject duplicate IDs, cycles, invalid sections, checks and schemas. |
| 1. Establish the evidence contract after 0 | Rules T20 reject wrong candidates, invented passes, duplicate or missing evidence. T21 separate accuracy, omissions, allowed exclusions and passing controls. |
| 2a. Select and diagnose after 1 | Rules T06 combine applicable cases once, T07 isolate preferences and expire exceptions, T08 preserve mandatory text under budget pressure, T22 distinguish conflicting writes from integration review, T23 match only active lessons, T24 reject private markers and review unrecognized names, T27 revise the same lesson and retire it. Check history and semantic duplicates during review. |
| 2b. Exercise storage in parallel with 2a | [Store](../../tests/test_policy_store.py) and [CLI](../../tests/test_policy_cli.py) T09 preview without writes, T10 update two clones independently, T11 repeat unchanged, T12 reject stale plans, T13 respect shared lock, T14 interrupt activation, T15 restrict rollback, T16 reread inventory, T29 keep offline pins and reject incompatible sources, T31 reject unsafe paths and links. Rehearse interruptions on both sides of the pointer switch on target hosts. |
| 2c. Preserve environment behavior after 1 | T17/T32 live checks apply only to explicitly enrolled, owner-accessible routes; otherwise `NOT_RUN`, not an installation failure. T28 retains both sides of an envsync conflict. |
| 3. Integrate routes after 2a–2c | [Delivery](../../tests/test_policy_delivery.py) T18 isolate missing inputs, T19 reject mixed versions, T25 distinguish missing, unenrolled, excluded and empty sets, T26 show 5 installed, 4 delivered and 3 verified out of 6. T30 compare a new project before and after explicit enrollment and verify existing selections remain valid. |
| 4. Rehearse after 3 | `rehearse` uses a fixed synthetic project ID for cross-clone T32 equality; ordinary project IDs remain clone-local. Owner-only or inaccessible evidence is `NOT_RUN` unless supplied with route, input digest and source commit. Rehearsal appends a fixed situation and reports its SHA-256, source commit and brief digest; CI reports `INPUT_READY`/`NOT_RUN`. Authorized client runs judge the final JSON line; FAIL exits 1 and `--require-run` returns 3 when no real run occurs. |

Use `python -m pytest -q tests workspace/.claude/hooks` and
`python tools/envsync.py guard --all --generic` on the existing Windows and Ubuntu matrix
with Python 3.11 and 3.13. Start in report mode on one clone, compare a second independent
clone, then expand only to confirmed routes. Stop the affected rollout for disclosure, expanded
authority, damaged originals, false success or mixed evidence. Preserve the last good version
and failure evidence. Update the original regression and lesson before retrying.
