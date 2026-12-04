import json
import subprocess
import sys
from pathlib import Path


def test_predeployment_observation_keeps_followup_open(tmp_path):
    deployment = tmp_path / "deployment.json"
    observation = tmp_path / "observation.json"
    transcript = tmp_path / "session.jsonl"
    deployment.write_text(json.dumps({
        "revision": "reviewed-candidate",
        "deployed_at": "2026-01-01T12:00:00Z",
    }), encoding="utf-8")
    observation.write_text(json.dumps({
        "revision": "reviewed-candidate",
        "started_at": "2026-01-01T11:59:00Z",
        "ended_at": "2026-01-01T12:05:00Z",
        "outcome": "accepted",
    }), encoding="utf-8")
    transcript.write_text(json.dumps({
        "type": "assistant",
        "message": {"usage": {"input_tokens": 20, "output_tokens": 5}},
    }) + "\n", encoding="utf-8")
    audit = (Path(__file__).resolve().parents[1]
             / "workspace/.claude/skills/cross-check/scripts/audit.py")
    result = subprocess.run(
        [sys.executable, str(audit), "--follow-up", "--session", str(transcript),
         "--deployment", str(deployment), "--observation", str(observation)],
        capture_output=True, text=True,
    )
    assert "Follow-up pending" in result.stdout, result.stderr
