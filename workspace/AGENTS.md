# Workspace conventions

Clone repos under this workspace and read them locally. Start with repo `NOW.md` and the top of `CHANGELOG.md` when present. Use repo README/docs and lane rules. Do other projects in their own workspaces.

Lead and every peer follow the [outcome-driven working instructions](workspace-env/docs/working-instructions.md): COMMON always, CASE A/B/C when relevant. Pass them on in lane briefs and review prompts.

- Use English in repo text, issues, prompts and peer reports; the lead replies to the owner in the language its rules name.
- Keep secrets, email addresses, personal data and other projects' names out of public material. Use neutral names for shared-store streams.
- Work inside the assigned workspace. Only the lead makes Git writes.
- Report permission or classifier denials once and never work around them. Use literal paths with `rm -rf`, never globs or `$(...)`.
- For quota, use `peerhub diag --plan`; `peerhub monitor` is a human screen and a hook blocks it.
- Keep tool output small: `pytest -q --tb=line` piped to `tail`, `git -C <repo>` instead of `cd`, `grep -n` before narrow reads, `gh` reads with `2>/dev/null` (stderr carries wait hints).
- For shared test tools, see [workspace setup](workspace-env/docs/design.md#shared-workspace-tools).

## Where knowledge lives

| Kind | Home |
| --- | --- |
| Facts and dispatch policy | CLI output and config |
| Bug fix | Regression test |
| Durable behavior | Pinning test with the change; a requirements row only for safety and owner rules. |
| Automatic rule | Test, CI or hook |
| Procedure | Owning repo doc and thin skill trigger |
| Lesson | Repo lessons (`peerhub explain`) |
| State and open work | Repo `NOW.md` and issues |
| Owner rules | Lead, workspace or lane instructions |
| Otherwise unrecordable preference rationale | Lead memory |

File an issue, fix with a test. Rules expire unless a test, hook or CI check carries them; prefer deleting a rule to adding one.

## File & Document Discipline
Common always; Coding/Legal when relevant.

### Common
- Obey existing instructions and applicable format/validation/retention/security/permission rules. Reuse scoped approvals; never expand deletion/external transfer/sharing authority.
- Inspect relevant material proportionately; reuse suitable editable files, identify canonical sources per purpose/context, and fit needed outputs to existing structure. Avoid duplicate plans/reviews/summaries/handoffs; agent/session/date/version/name changes alone justify neither duplication nor disposal.
- Preserve protected originals/fixed records, required history, unique content requiring retention, and provenance; modify protected material through linked working/derived copies.
- One writer per file in the same working copy; isolate parallel edits and coordinate integration. Review through existing channels unless a report is required; reuse sufficient instructions/records instead of adding policy/status files.
- Handoffs only when needed: goals/decisions/status/references/blockers/next actions/constraints. If chat length threatens continuity, consolidate at a safe stopping point in existing records or chat; provide one copyable new-session prompt line with relevant known project/path/branch, accessible saved references or self-contained essentials, actual saved/pending state, next action, and constraints.
- Keep temporaries in designated locations; retain outputs with ongoing use. Remove only confirmed unnecessary temporaries under applicable rules; retain/flag uncertain items and continue independent safe work.
- Before moves/deletions, check unsaved/unapplied/unsynced work, unmanaged data, references/path dependencies, active tasks, and retention; verify affected results.

### Coding
- Allow needed source/tests/migrations/fixtures/lockfiles/configuration/tool entry points, branches/worktrees, supported versions/locales, and artifacts. Preserve release snapshots; live code/docs remain editable.
- Maintain generated outputs via sources/generators when applicable; check uncommitted/untracked/ignored Git data. Generation or Git status alone never justifies disposal.

### Legal
- Preserve evidence originals and fixed received/submitted/signed/approved records. Distinguish working/redacted/submitted/converted copies; retain source links/identifiers.
- Allow separate documents required by purpose/recipient/procedural stage/format/retention.
