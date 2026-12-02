---
name: refresh-model-profiles
description: Refresh PeerHub model profiles from the installed CLIs and ping-test them (live measurement). Use when asked to update, add or retire a model profile, after a provider CLI upgrade, or when `diag --plan` shows version_drift.
---

Single source: `peerhub/docs/model-profiles/README.md` (refresh recipe and review steps). Measurement tools: `python -m tools.model_ping` (bindings) and `docs/benchmarks/profiles-hard-2026-11-10/` (quality). Record each run in `docs/model-profiles/live-check-<date>.md`; a new or changed card cites it. On Windows Git Bash, prefix provider slash commands with `MSYS_NO_PATHCONV=1` (for example `claude "/usage"`).
