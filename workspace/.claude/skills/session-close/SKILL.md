---
name: session-close
description: Close a lead session in this workspace without leaving state behind, and promote what was learned to its durable home. Use when the owner says to wrap up, end or hand off a session, or when the SessionStart hygiene hook lists leftovers you own.
---

1. Repos you touched: `NOW.md` current (state, next steps; under 30 lines); anything that must survive is committed or filed as a GitHub issue in the owning repo.
2. Git: delete your merged branches (local and remote) and your worktrees (`git worktree remove <path>`); never switch or delete a checkout another session owns.
3. Scratch: empty `_inbox/tmp/` of what you created (literal paths, no globs); owner files in `_inbox/` stay.
4. Promote (one home per kind, see "Where knowledge lives" in the workspace AGENTS.md): for each lesson of this session, put it in the most executable home that can hold it: tool output, config or test > hook > skill > repo doc > instruction file > memory. Delete a memory or instruction line that a higher home now enforces.
5. Hand-off: give the owner one English paste-ready prompt for other sessions only when they must act differently.
6. Re-run `python .claude/hooks/session_hygiene.py` from the workspace root; it prints nothing when clean.
