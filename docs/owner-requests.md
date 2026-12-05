# Owner requests

Standing owner rules and policy decisions. See the [archive](owner-requests-archive.md) for past requests.

| # | Date | Owner's words (translated) | Interpretation | Home (where enforced) | Status |
| --- | --- | --- | --- | --- | --- |
| 6 | 2026-12-02 | Absorb each AI CLI's peculiarities in its adapter as far as possible, and keep the adapter interface as common as possible. | Shared PeerHub code names no provider; a ratchet test stops new provider branches outside adapters. | PeerHub `docs/requirements.md` (`R-adapter-boundary`) and the provider branch ratchet test | active |
| 7 | 2026-12-02 | Rounding only in the view layer. | Wording kept as the extended row (owner chose it): facts keep provider precision; decisions use unrounded values; exhaustion means an observed zero reserve. | PeerHub `docs/requirements.md` (`R-view-only-rounding`) and its probe, plan and report tests | active |
| 10 | 2026-12-02 | Keep the ledger in the public workspace repo. | This file, neutral wording. | This ledger (changes through PRs) | active |
| 53 | 2026-12-03 | Reports to the owner in Korean. | Already the rule in `CLAUDE.md`; short status lines had slipped into English. | Workspace `CLAUDE.md` (owner-facing reports) | active |
| 91 | 2026-12-04 | Keep PeerHub #506 (collaboration evidence export) open. | Stays in the backlog; no work scheduled. | PeerHub issue #506 | active |
| 92 | 2026-12-04 | API peers without a mapped quota pool are availability-only (recommended option). | API peers are not dispatch targets; they serve only as availability evidence (for example the row #87 fallback check). | PeerHub dispatch config and its test | in progress |
| 96 | 2026-12-04 | Tests already gate changes, so drop most reviews (recommended option A). | Routine code and docs PRs: CI only. Release tooling, safety and data-loss paths: one independent review at PR time. No release-time review. | Workspace `CLAUDE.md` (Review), PeerHub `CONTRIBUTING.md#releasing`, `tools/release_flow.py` | active |
| 97 | 2026-12-05 | Unify everything that affects a peer session across cc, cx and ag; differences only as named options. | PeerHub stays independent of workspace-env: `diag` shows which instruction files each peer loads so the lead notices differences; owner defines named exceptions and ceilings, lead selects per task; unknown capabilities reported during migration, then required gaps block before launch. | PeerHub `docs/design/peer-environment-parity.md` (PR #604), issue #603 | active |
| 98 | 2026-12-05 | Drop the provider live gate from the release path; fix the process, not each stop. | `release_flow run` is one idempotent command; live tests stay on demand and never block a release. | PeerHub PR #606 | active |
| 99 | 2026-12-05 | Remove every inefficiency from local change to PyPI; relax strict up-to-date merging (recommended). | Disable strict in ruleset main-ci-pass after the main CI verifier lands; keep required ci-pass and auto-merge. | PeerHub `docs/design/dev-cycle-2026-12-05.md` | active |
| 100 | 2026-12-05 | Share the file and documentation discipline with every peer. | Condensed into the workspace `AGENTS.md` (read by cc, cx and ag); full text in the active design brief. | Workspace `AGENTS.md` (Files and documents) | active |
| 101 | 2026-12-05 | Background jobs were reaped twice under memory pressure; switch to foreground waits (recommended). | Lead waits on CI and peers in the foreground with a timeout up to 10 minutes instead of background shells. | Workspace `CLAUDE.md` (Context) | active |
