# Workspace conventions

Clone repos under this workspace and read them locally. Start with repo `NOW.md` and the top of `CHANGELOG.md` when present. Use repo README/docs and lane rules. Do other projects in their own workspaces.

- Use English in repo text, issues, prompts and peer reports; the lead replies to the owner in the language its rules name.
- Keep secrets, email addresses, personal data and other projects' names out of public material. Use neutral names for shared-store streams.
- Work inside the assigned workspace. Only the lead makes Git writes.
- Report permission or classifier denials once and never work around them. Use literal paths with `rm -rf`, never globs or `$(...)`.
- For quota, use `peerhub diag --plan`; `peerhub monitor` is a human screen and a hook blocks it.
- Keep tool output small: `pytest -q --tb=line` piped to `tail`, `git -C <repo>` instead of `cd`, `grep -n` before narrow reads.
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

## Files and documents

- Update the file that already serves a purpose; one canonical document per topic. No copies named FINAL, v2, backup
  or by session or date; keep intentional release snapshots.
- Reuse the existing handoff entry point (status, references, blockers, next actions). Temporary outputs stay in the
  task workspace; at completion keep only outputs with an ongoing purpose.
- One active writer per shared file; reviewers reply through the existing channel. Before moving or removing files,
  check uncommitted changes, untracked data, references and active work.
