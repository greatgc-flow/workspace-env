"""Report the lead's context budget on Stop and inject the handoff on clear."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from time import time

STATE_DIR = Path(__file__).resolve().parents[2] / "_inbox" / "tmp" / ".context_budget"
HANDOFF_PATH = STATE_DIR.parent / "lanes" / "handoff.md"
HANDOFF_MAX_AGE = 12 * 60 * 60
HANDOFF_MAX_BYTES = 2 * 1024
HANDOFF_TRUNCATED = b"\n[Handoff truncated]\n"
TAIL_BYTES = 2 * 1024 * 1024
REMINDER_GROWTH = 20_000
TOKEN_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def context_tokens(transcript: Path) -> int | None:
    with transcript.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        start = max(0, size - TAIL_BYTES)
        stream.seek(start)
        tail = stream.read(size - start)
    for line in reversed(tail.split(b"\n")):
        try:
            row = json.loads(line)
        except ValueError:
            # A bounded read can start partway through the first JSONL record.
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant":
            continue
        message = row.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if isinstance(usage, dict):
            counts = [usage.get(field, 0) for field in TOKEN_FIELDS]
            if all(type(count) is int and count >= 0 for count in counts):
                return sum(counts)
    return None


def record_reminder(session_id: str, tokens: int, stop: int) -> bool:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # Claim the reminder in one transaction, skipping it if another hook holds the lock.
    with closing(sqlite3.connect(STATE_DIR / "reminders.sqlite3", timeout=0)) as state, state:
        state.execute("BEGIN IMMEDIATE")
        state.execute("CREATE TABLE IF NOT EXISTS reminders (session_id TEXT PRIMARY KEY, tokens INTEGER NOT NULL)")
        update = state.execute(
            "INSERT INTO reminders VALUES (?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET tokens = excluded.tokens "
            "WHERE excluded.tokens - reminders.tokens >= ? "
            "OR (reminders.tokens < ? AND excluded.tokens >= ?)",
            (session_id, tokens, REMINDER_GROWTH, stop, stop),
        )
        return update.rowcount == 1


def inject_handoff() -> None:
    try:
        with HANDOFF_PATH.open("rb") as handoff:
            if time() - os.fstat(handoff.fileno()).st_mtime > HANDOFF_MAX_AGE:
                return
            preview = handoff.read(HANDOFF_MAX_BYTES + 1)
            digest = sha256(preview)
            while chunk := handoff.read(64 * 1024):
                digest.update(chunk)

        consumed = HANDOFF_PATH.parent / ".handoff_consumed"
        consumed.mkdir(exist_ok=True)
        # Claim this content hash before writing so concurrent clears only inject it once.
        (consumed / digest.hexdigest()).touch(mode=0o600, exist_ok=False)
    except OSError:
        return

    marker = b""
    if len(preview) > HANDOFF_MAX_BYTES:
        marker = HANDOFF_TRUNCATED
        preview = preview[:HANDOFF_MAX_BYTES - len(marker)]
    sys.stdout.buffer.write(preview.decode("utf-8", errors="ignore").encode("utf-8") + marker)


def main() -> None:
    try:
        hook_input = json.load(sys.stdin)
        session_id = hook_input["session_id"]
        if not isinstance(session_id, str) or not session_id:
            return
        warn = int(os.environ.get("LEAD_CONTEXT_WARN", "150000"))
        stop = int(os.environ.get("LEAD_CONTEXT_STOP", "180000"))
        tokens = context_tokens(Path(hook_input["transcript_path"]))
        if tokens is None or tokens < min(warn, stop) or not record_reminder(session_id, tokens, stop):
            return

        if tokens >= stop:
            status = f"Lead context has reached the stop budget ({tokens:,} tokens)."
        else:
            status = f"Lead context has reached the warning budget ({tokens:,} tokens)."
        print(json.dumps({"systemMessage": (
            f"{status} At the next task boundary, write your handoff and ask the owner to run /clear."
        )}))
    except Exception:
        # A missing transcript or an unreadable state must never interrupt Stop.
        return


if __name__ == "__main__":
    if sys.argv[1:] == ["handoff"]:
        inject_handoff()
    else:
        main()
