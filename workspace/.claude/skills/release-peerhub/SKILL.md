---
name: release-peerhub
description: Release a PeerHub version from a reviewed branch to PyPI. Use when the release bar is met or the owner says to release peerhub.
---

The procedure is `peerhub/CONTRIBUTING.md` "Releasing" (single source). Lead checklist on top of it:

1. Bar: mean review score >= 80, no functional defect (`cross-check` skill), local full suite `python -m pytest -q -n 6` and `python -m pyright` green.
2. Before the PR, eyeball every CLI output from the branch: `guide`, `explain` (list and changed topics), `--help`, `diag --plan` (text and `--json`), `monitor --snapshot` compact and `--expand`, `profile list`, `profile check`. Use a copy of the store for anything that writes.
3. Same PR: `_version.py`, `CHANGELOG.md` `## [X.Y.Z] - date`, `docs/STATUS.md` heading, `NOW.md`, lessons `updated = "X.Y.Z"` and regenerated `docs/lessons.md`; owner rows only with owner approval.
4. PR -> squash merge once the local suite and pyright are green and the light PR CI shows `ci-pass` (ruleset `main-ci-pass` requires it; candidate CI still gates publishing) -> `python -m tools.release_flow run --version X.Y.Z` (fast track: candidate CI and the live gate run at once; add `--ci-first` only when `diag --plan` shows a gate pool low, so a red CI cannot waste its quota) -> `gh release edit vX.Y.Z --draft=false` -> watch `publish.yml` -> verify PyPI (`pip index versions peerhub`).
5. Upgrade the shared venv with `peerhub update --plan` only when no other session's ask is running; otherwise hand it off.
