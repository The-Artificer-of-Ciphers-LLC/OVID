# Phase 5: CLI Scanner Tool - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-30
**Phase:** 5-CLI Scanner Tool
**Areas discussed:** Disc access & mounting, Auth & credentials, Auto-submit & batch behavior, Packaging & distribution

---

## Disc access & mounting

| Question | Options | Selected |
|----------|---------|----------|
| Raw-device mounting | Hybrid auto-mount via user-space helper / CLI mounts with elevation / user must pre-mount | Hybrid (✓) |
| Platform device addressing | Auto-discover with no path / explicit path required / auto-discover but reject raw on macOS | Auto-discover (✓) |
| Failure UX | Rich + stable exit codes + --json / human messages only / quiet single code | Rich + codes + --json (✓) |
| Post-scan disc handling | --eject flag, stay mounted by default / always eject / never touch mount | --eject flag (✓) |
| ISO reading | Direct read, never mount / mount on parse failure / planner decides | Direct read (✓) |
| Multi-drive behavior | First loaded drive + --drive / error if ambiguous / ignore | First loaded + --drive (✓) |
| Headless/container support | Desktop-first + documented manual mount / first-class privileged fallback / research | Desktop-first (✓) |
| macOS Blu-ray UDF 2.5 | Research mount-free BD reads / clear error pointing at Linux / third-party driver guidance | Research mount-free reads (✓) |
| Disc readiness timing | --wait [SECS] flag, fail fast default / always wait ~10s / no waiting | --wait flag (✓) |
| Auto-mount cleanup | Leave mounted on failure / always unmount / never unmount | Leave on failure (✓) |
| Ripped-folder source | All source types / discs+ISOs only / scan yes but not batch | All source types (✓) |
| Busy-drive detection | Best-effort pre-check / no pre-check | Best-effort (✓) |
| Progress output | Rich stage labels / plain lines / silent | Rich stages (✓) |

**Notes:** User repeatedly chose "More questions" to deepen this area (14 turns); all selections as above with recommended options accepted.

---

## Auth & credentials

| Question | Options | Selected |
|----------|---------|----------|
| Credential persistence | Config file + overrides / env only / flags only | Config file (✓) |
| Login flow | Browser OAuth + auto-refresh / paste PAT / device-code flow | Browser OAuth (✓) |
| Unauthenticated miss | Best-effort partial run / require login upfront / partial + outbox spool | Best-effort (✓) |
| Token storage protection | Plain 0600 file / OS keyring / keyring-only | Plain 0600 (✓) |
| Provider selection | --provider, GitHub default / always prompt / GitHub only | --provider GitHub default (✓) |
| Default API URL | Default oviddb.org / require explicit | oviddb.org (✓) |
| Logout semantics | Local wipe + server revoke / local only / no logout | Local + revoke (✓) |
| whoami command | Yes / fold into login / skip | Yes (✓) |
| Config format | TOML + backport / JSON / key=value | TOML (✓; later simplified to stdlib tomllib via Python-floor raise) |
| Windows boundary | Best-effort unsupported / full third platform / refuse | Best-effort unsupported (✓) |
| Token scoping | Full-scope now, defer scoped / scoped this phase | Full-scope, defer (✓) |
| 30-day refresh horizon | Proactive warning + sliding research / extend TTL / silent | Warning + research (✓) |
| Login URL presentation | Auto-open + print URL / print only | Auto-open + print (✓) |
| Per-server credential keying | Keyed by server URL / single account | Keyed by URL (✓) |
| Concurrent refresh race | File lock / single-process docs / research | File lock (✓) |

**Notes:** 15 decisions; deferred ideas captured (keyring, scoped tokens).

---

## Auto-submit & batch behavior

| Question | Options | Selected |
|----------|---------|----------|
| Auto-mode submission payload | Structure + bdmt hints, never auto-TMDB / auto-TMDB on confident match / structure only | Structure + hints (✓) |
| Submission consent | Silent + --dry-run / confirm every submit / first-run consent | Silent + --dry-run (✓) |
| Duplicate fingerprints in batch | In-run dedupe / process every file / dedupe and fail | In-run dedupe (✓) |
| Mid-run failure policy | Continue + summary + exit code / stop at first / continue + resume file | Continue (✓) |
| HTTP 429 policy | Honor Retry-After + backoff / fail file / pause batch | Backoff + retry (✓) |
| Batch parallelism | Sequential / --jobs N / auto-parallel | Sequential (✓) |
| Interactive disc-swap loop | Defer (shell loop suffices) / ship --loop / --stdin file list | Defer (✓) |
| Batch input shape | Recursive folder / top-level only / folder or explicit files | Recursive (✓) |
| Result UX | Entry card + hints / minimal lines / cards without nudge | Card + hints (✓) |
| Success exit-code contract | Exit 0 all successes, JSON carries state / distinct success codes / STATUS= word | JSON carries state (✓) |

---

## Packaging & distribution

| Question | Options | Selected |
|----------|---------|----------|
| Distribution channels | PyPI only / PyPI + GitHub Release binaries / binaries primary | **PyPI + GitHub Release binaries** (user chose non-default) |
| macOS Gatekeeper | Conditional sign+notarize / unsigned + xattr docs / signing mandatory | Conditional signing (✓) |
| Release version | 0.3.0 milestone-tracking / 1.0.0 / 0.2.1 | 0.3.0 (✓) |
| Release plumbing | Tag-triggered CI + trusted publishing / CI builds, human publishes / manual | Tag-triggered CI (✓) |
| Install docs placement | README + site page / site only / README only | README + site (✓) |
| requires-python floor | >=3.10 / >=3.11 / keep >=3.9 | **>=3.11** (user chose non-default; drops tomli backport) |
| Binary shapes/arches | tar.gz incl. aarch64 / x86_64 only / native formats | tar.gz universal2+x86_64+aarch64 (✓) |
| Package split | One ovid-client / split ovid + library | One package (✓) |

**Notes:** Two non-recommended selections: dual-channel distribution (PyPI + binaries) and the >=3.11 Python floor.

---

## Claude's Discretion

Exit-code numeric assignments and JSON field naming; auto-mount locations and helper commands; eject implementation; backoff/poll/warning tuning; rich styling; lock mechanism; PyInstaller spec and CI matrix details; test fixture design; config table naming.

## Deferred Ideas

- OS keyring token storage (macOS Keychain / Secret Service)
- Scoped CLI tokens (submit-only authority) — API auth work
- Interactive disc-swapping loop (`--loop`/`--watch`)
- Windows as a supported platform
- dmg/deb/rpm/AppImage binary formats
