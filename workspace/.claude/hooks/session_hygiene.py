"""SessionStart hook: print leftover state that the last session close should have cleared (stdout becomes session context).

Fast, read-only, no network. Silent when everything is clean, so it costs no tokens in the normal case.
The close procedure itself lives in the workspace skill `session-close`.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
REPOS = ("peerhub", "VerySimpleGuide", "review-bench-private", "workspace-env", "workspace-env/workspace-env-private")
LEDGER = WORKSPACE / "workspace-env" / "docs" / "owner-requests.md"   # rows with status `deferred` are owner reminders
TMP = WORKSPACE / "_inbox" / "tmp"


def git(repo: Path, *args: str) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line for line in out.stdout.splitlines() if line.strip()]


def main() -> None:
    notes: list[str] = []
    for name in REPOS:
        repo = WORKSPACE / name
        if not (repo / ".git").exists():
            continue
        trees = [t.removeprefix("worktree ") for t in git(repo, "worktree", "list", "--porcelain") if t.startswith("worktree ")]
        extra = [t for t in trees if Path(t).resolve() != repo.resolve()]
        if extra:
            notes.append(f"{name}: {len(extra)} extra worktree(s): {', '.join(extra)}")
        # Squash merges delete the remote branch, so a merged branch shows as "[gone]" (git branch --merged misses squashes).
        refs = git(repo, "for-each-ref", "--format=%(refname:short) %(upstream:track)", "refs/heads")
        stale = [r.split()[0] for r in refs if r.endswith("[gone]")]
        if stale:
            notes.append(f"{name}: local branch(es) whose remote is gone (merged?): {', '.join(stale)}")
        current = git(repo, "branch", "--show-current")
        if current and current[0] != "main":
            notes.append(f"{name}: main checkout is on '{current[0]}' (another session may own it; do not switch it)")
    if TMP.is_dir():
        entries = sorted(p.name for p in TMP.iterdir())
        if entries:
            shown = ", ".join(entries[:8]) + (" ..." if len(entries) > 8 else "")
            notes.append(f"_inbox/tmp not empty ({len(entries)}): {shown}")
    if LEDGER.is_file():
        rows = [r.split("|") for r in LEDGER.read_text(encoding="utf-8").splitlines() if r.startswith("| ")]
        due = [f"#{c[1].strip()} {c[3].strip()[:90]}" for c in rows if len(c) > 6 and c[6].strip() == "deferred"]
        if due:
            notes.append("owner reminders (ledger rows `deferred`; ask the owner whether their condition is met): " + "; ".join(due))
    if notes:
        print("Workspace hygiene (SessionStart hook; leftovers from an earlier session, which may still be running):")
        for note in notes:
            print(f"- {note}")
        print("Clear only what you own; see the `session-close` skill.")


if __name__ == "__main__":
    main()
