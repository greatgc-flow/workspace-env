---
name: session-close
description: Close or hand off a lead session, or clear owned leftovers reported by the hygiene hook.
---

Follow [session close](../../../workspace-env/docs/design.md#session-close) and the workspace knowledge-placement table.

For a tracked deployment, run the follow-up audit once at task close with the reviewed receipt, local observation and task transcript.

```sh
python .claude/skills/cross-check/scripts/audit.py --follow-up --deployment DEPLOYMENT.json --observation OBSERVATION.json --session SESSION.jsonl
```

Keep the tracking issue open while the follow-up is pending.
