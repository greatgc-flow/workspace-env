"""SessionStart hook: print leftover state that the last session close should have cleared (stdout becomes session context).

Fast, read-only, no network. Silent when everything is clean, so it costs no tokens in the normal case.
The close procedure itself lives in the workspace skill `session-close`.
"""
from __future__ import annotations

import re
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


def _parse_version(text: str) -> tuple[int, ...] | None:
    if not re.fullmatch(r"\d+(?:\.\d+)*", text):
        return None
    return tuple(int(part) for part in text.split("."))


def _installed_peerhub_version() -> tuple[str, tuple[int, ...]] | None:
    try:
        out = subprocess.run(["peerhub", "--version"], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    m = re.search(r"\b(\d+(?:\.\d+)+)\b", f"{out.stdout}\n{out.stderr}")
    if not m:
        return None
    ver_str = m.group(1)
    parsed = _parse_version(ver_str)
    return (ver_str, parsed) if parsed is not None else None


def _latest_peerhub_tag(repo: Path) -> tuple[str, tuple[int, ...]] | None:
    if not (repo / ".git").exists():
        return None
    candidates: list[tuple[tuple[int, ...], str]] = []
    for tag in git(repo, "tag", "--list", "v*"):
        raw = tag.strip()
        if not raw.startswith("v"):
            continue
        ver_str = raw[1:]
        parsed = _parse_version(ver_str)
        if parsed is not None:
            candidates.append((parsed, ver_str))
    if not candidates:
        return None
    width = max(len(p) for p, _ in candidates)
    best_parsed, best_str = max(candidates, key=lambda item: item[0] + (0,) * (width - len(item[0])))
    return best_str, best_parsed


def check_peerhub_version(workspace: Path = WORKSPACE) -> str | None:
    """Return a hygiene note if installed peerhub lags the latest local release tag."""
    installed = _installed_peerhub_version()
    latest = _latest_peerhub_tag(workspace / "peerhub")
    if installed is None or latest is None:
        return None
    inst_str, inst_ver = installed
    lat_str, lat_ver = latest
    width = max(len(inst_ver), len(lat_ver))
    if inst_ver + (0,) * (width - len(inst_ver)) < lat_ver + (0,) * (width - len(lat_ver)):
        return (
            f"peerhub installed {inst_str} < released {lat_str}: "
            f"upgrade when no asks run (peerhub diag running), then python -m pip install -U peerhub=={lat_str}"
        )
    return None


def check_cli_surface(workspace: Path = WORKSPACE) -> str | None:
    """Owner rule 2026-12-10: when an AI CLI changes, scan its command surface and reflect the change."""
    repo = workspace / "peerhub"
    if not (repo / "tools" / "cli_surface.py").is_file():
        return None
    try:
        run = subprocess.run(["python", "-m", "tools.cli_surface", "status"], cwd=repo, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if run.returncode == 0:
        return None
    detail = " ".join((run.stdout + run.stderr).split())[:200]
    return (f"AI CLI changed ({detail}): in peerhub run `python -m tools.cli_surface check`, fix USED-BY impacts "
            "(adapters, docs, profiles), then `python -m tools.cli_surface update` in the same PR")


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
    cli = check_cli_surface(WORKSPACE)
    if cli:
        notes.append(cli)
    drift = check_peerhub_version(WORKSPACE)
    if drift:
        notes.append(drift)
    if notes:
        print("Workspace hygiene (SessionStart hook; leftovers from an earlier session, which may still be running):")
        for note in notes:
            print(f"- {note}")
        print("Clear only what you own; see the `session-close` skill.")


if __name__ == "__main__":
    main()
