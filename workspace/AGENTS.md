# Workspace conventions

Clone repos under this workspace and read them locally. Start with repo `NOW.md` and the top of `CHANGELOG.md` when present. Use repo README/docs and lane rules. Do other projects in their own workspaces.

- Use English in repo text, issues, prompts and peer reports; the lead replies to the owner in the language its rules name.
- Keep secrets, email addresses, personal data and other projects' names out of public material. Use neutral names for shared-store streams.
- Work inside the assigned workspace. Only the lead makes Git writes.
- Report permission or classifier denials once and never work around them. Use literal paths with `rm -rf`, never globs or `$(...)`.
- For quota, use `peerhub diag --plan`, never `peerhub monitor` (human screen). See `peerhub explain parallel-quota`.
- For shared test tools, see [workspace setup](workspace-env/docs/design.md#shared-workspace-tools).

## Where knowledge lives

| Kind | Home |
| --- | --- |
| Facts and dispatch policy | CLI output and config |
| Bug fix | Regression test |
| Durable behavior | Owning repo requirements row and pinning test with the change; reuse existing coverage. Owner words are frozen. |
| Automatic rule | Test, CI or hook |
| Procedure | Owning repo doc and thin skill trigger |
| Lesson | Repo lessons (`peerhub explain`) |
| State and open work | Repo `NOW.md` and issues |
| Owner rules | Lead, workspace or lane instructions |
| Otherwise unrecordable preference rationale | Lead memory |

Measure or review, file an issue, fix with a test, release and measure again. At session close, promote lessons and delete superseded copies.
