---
name: session-close
description: Close a lead session.
---

From the workspace root, commit and push synced files with one envsync cycle (the same cycle the removed Stop hook ran):
`python -c "import json,os; print(json.dumps({'cwd': os.getcwd()}))" | python workspace-env/tools/envsync.py hook stop`.

Remove your own merged worktrees with `git worktree remove`. Use `git branch -D` only for your local branches
marked `[gone]` in `git branch -vv` whose pull request is merged (`gh pr list --state merged --head <branch>`); otherwise report them.

Report only what needs an owner decision.
