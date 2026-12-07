---
phase: "05"
slug: "cli-scanner-tool"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
nyquist_compliant: false
wave_0_complete: false
created: "2026-11-30"
---

# Phase 05 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.
> Filled from 05-RESEARCH.md §Validation Architecture by plan-phase.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.0.2 (repo-root `.venv`, Python 3.14.10; ovid-client editable-installed — the client package has its own `tests/` and NO separate venv) |
| **Config file** | `ovid-client/pyproject.toml` `[tool.pytest.ini_options]` (marker: `real_disc`) |
| **Quick run command** | `cd /Users/trekkie/projects/OVID/ovid-client && ../.venv/bin/python -m pytest tests/ -x -q` |
| **Full suite command** | `cd /Users/trekkie/projects/OVID/ovid-client && ../.venv/bin/python -m pytest tests/ -v --tb=short` (plus `cd /Users/trekkie/projects/OVID/api && ../.venv/bin/python -m pytest tests/ -q` whenever an API task landed — plan 04) |
| **Estimated runtime** | quick ~2 s (baseline 276 passed / 16 skipped in 0.54 s); full client+api ~60 s |

Phase gate (before `/gsd-verify-work`): full client + api + E2E (`PYTHONPATH=api python -m pytest tests/` from repo root) + `.venv/bin/mkdocs build --strict` green.

---

## Sampling Rate

- **After every task commit:** `cd /Users/trekkie/projects/OVID/ovid-client && ../.venv/bin/python -m pytest tests/ -x -q` (keep under ~10 s)
- **After every plan wave:** `cd /Users/trekkie/projects/OVID/ovid-client && ../.venv/bin/python -m pytest tests/ -v --tb=short` **plus** `cd /Users/trekkie/projects/OVID/api && ../.venv/bin/python -m pytest tests/ -q` if any API task landed (wave 3)
- **Before `/gsd-verify-work`:** full client + api + E2E + `mkdocs build --strict` must be green
- **Max feedback latency:** 60 seconds

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 05-01-01 | 01 | 1 | CLI-01, CLI-04 | T-05-01, T-05-02 | identity-free auto payload; no local paths in output | unit (TDD RED→GREEN) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_errors.py tests/test_cli_scan.py -x -q` | ❌ W0 (created in RED step) | ⬜ pending |
| 05-01-02 | 01 | 1 | CLI-01, CLI-04 | T-05-03 | pending-login exit 0 (R-D1) | unit | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_scan.py -x -q` | ❌ W0 (extend) | ⬜ pending |
| 05-02-01 | 02 | 2 | CLI-01 | T-05-05 | subprocess list-argv only, no shell mode | unit (stubbed transcripts) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_mount.py -x -q` | ❌ W0 | ⬜ pending |
| 05-02-02 | 02 | 2 | CLI-01 | T-05-06, T-05-07 | unmount only self-created mounts; no privileged mount path | unit + human-check (hardware) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_scan.py -x -q` | ❌ W0 (extend) | ⬜ pending |
| 05-03-01 | 03 | 2 | CLI-01 | T-05-08, T-05-09, T-05-10 | 0600 token at rest, flock atomicity, per-server isolation | unit | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_config.py -x -q` | ❌ W0 | ⬜ pending |
| 05-03-02 | 03 | 2 | CLI-01, CLI-03 | T-05-11 | capped 429 backoff on one shared path | unit | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_client.py tests/test_cli_lookup.py tests/test_cli_submit.py -x -q` | ✅ (extend) | ⬜ pending |
| 05-04-01 | 04 | 3 | CLI-01 | T-05-12 | fail-closed redirect allowlist + loopback-only exception | unit (api) | `cd api && ../.venv/bin/python -m pytest tests/test_auth_cli_redirect.py -x -q` | ❌ W0 | ⬜ pending |
| 05-04-02 | 04 | 3 | CLI-01 | T-05-13, T-05-14 | state-checked one-shot loopback listener; no token logging | unit + human-check (live login) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_login.py -x -q` | ❌ W0 | ⬜ pending |
| 05-05-01 | 05 | 4 | CLI-02 | T-05-17 | identity only on explicit user confirmation | unit (CliRunner input scripts) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_scan.py -k wizard -x -q` | ❌ W0 (extend) | ⬜ pending |
| 05-05-02 | 05 | 4 | CLI-03 | T-05-16, T-05-18, T-05-19 | always-finish; exit 20 on any failure; walk root confinement | unit | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_scan.py -k batch -x -q` | ❌ W0 (extend) | ⬜ pending |
| 05-06-01 | 06 | 5 | CLI-05 | T-05-20 | wheel carries every module at locked version | build gate | `cd ovid-client && ../.venv/bin/python -m build && unzip -l dist/ovid_client-0.3.0-py3-none-any.whl \| grep -c "scan.py\|mount.py\|config.py\|login.py\|errors.py"` | ✅ | ⬜ pending |
| 05-06-02 | 06 | 5 | CLI-05 | T-05-20, T-05-21, T-05-22, T-05-23 | twine check + tag==version + lipo-verified universal2 | CI (proven in plan 07) + local YAML/grep gates | `cd /Users/trekkie/projects/OVID && .venv/bin/python -c "import yaml; yaml.safe_load(open('.github/workflows/release.yml'))"` + plan-06 Task-2 grep gates | ✅ (extend) | ⬜ pending |
| 05-06-03 | 06 | 5 | CLI-06 | — | docs match frozen contract; no privileged-mount primary path | doc build gate | `cd /Users/trekkie/projects/OVID && .venv/bin/mkdocs build --strict` | ❌ W0 (installation.md) | ⬜ pending |
| 05-07-01 | 07 | 6 | CLI-05 | T-05-24 | publication authorized by human only | checkpoint:decision (blocking-human) | n/a — gate is the control | ✅ | ⬜ pending |
| 05-07-02 | 07 | 6 | CLI-05 | T-05-24, T-05-25 | published artifact integrity verified | external verification | `gh run list --workflow=release.yml --branch refs/tags/ovid-client-v0.3.0 --limit 1` + `curl -s https://pypi.org/pypi/ovid-client/json` + `gh release view ovid-client-v0.3.0` + clean-venv `pip install ovid-client==0.3.0` | ✅ | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

All Wave-0 test scaffolds are created inside the plans that need them (TDD RED steps create the test file before production code; no separate Wave-0 plan required):

- [ ] `ovid-client/tests/test_cli_scan.py` — CLI-01/02/03 + scan-level CLI-04 assertion — **created by 05-01 Task 1 (RED), extended by 05-02/05-05**
- [ ] `ovid-client/tests/test_errors.py` — exit-code/JSON contract table — **created by 05-01 Task 1 (RED)**
- [ ] `ovid-client/tests/conftest.py :: make_test_iso()` — synthetic pycdlib bridge-format VIDEO_TS ISO (pycdlib writes what it can read; BD ISOs are deliberately NOT generatable — R-01) — **created by 05-01 Task 1**
- [ ] `ovid-client/tests/test_mount.py` — canned udisksctl/diskutil transcripts — **created by 05-02 Task 1**
- [ ] `ovid-client/tests/test_config.py` — precedence/per-server/0600/lock/corrupt-file — **created by 05-03 Task 1**
- [ ] `api/tests/test_auth_cli_redirect.py` — loopback accept/reject matrix — **created by 05-04 Task 1**
- [ ] `ovid-client/tests/test_cli_login.py` — fake OAuth server on 127.0.0.1, state param, timeout — **created by 05-04 Task 2**
- [ ] `docs/installation.md` + `mkdocs.yml` nav entry (same task; `mkdocs build --strict` gate) — **created by 05-06 Task 3**
- [ ] CI `twine check` step in the PyPI job — **added by 05-06 Task 2**
- No framework install needed (pytest 9.0.2 present; ovid-client editable-installed in root `.venv`; mkdocs + build + pyyaml present in `.venv/bin`)

---

## Probe Resolution Ledger (edge-probe — no-silent-drop equality: 17 = 15 authored truths + 2 flagged assumptions)

| # | Req | Category | Resolution | Where pinned |
|---|-----|----------|------------|--------------|
| 1 | CLI-01 | idempotency | explicit truth — second scan resolves known, submits nothing | 05-01 must_haves + `test_scan_known_disc_no_submit` |
| 2 | CLI-01 | concurrency | explicit truth — config writes flock + atomic replace, never half-written | 05-03 must_haves + `test_concurrent_save` |
| 3 | CLI-02 | boundary | explicit truth — disc# rejects outside 1..total, accepts endpoints | 05-05 must_haves + `test_scan_wizard_disc_boundary` |
| 4 | CLI-02 | empty | explicit truth — empty TMDB results degrade to manual entry | 05-05 must_haves + `test_scan_wizard_empty_tmdb_falls_back` |
| 5 | CLI-02 | encoding | explicit truth — prompt text passes verbatim; no client-side normalization | 05-05 must_haves + `test_scan_wizard_verbatim_edition` |
| 6 | CLI-02 | precision | explicit truth — 90 kHz integer path unchanged; scan adds no rounding | 05-05 must_haves (assertion rides existing parser tests + payload test) |
| 7 | CLI-02 | idempotency | explicit truth — wizard on known disc shows card, submits nothing | 05-05 must_haves + `test_scan_wizard_known_disc_no_submit` |
| 8 | CLI-02 | concurrency | explicit truth — abort before final submit POSTs nothing | 05-05 must_haves + `test_scan_wizard_abort_posts_nothing` |
| 9 | CLI-03 | adjacency | explicit truth — same fingerprint → "duplicate of <file>", map unpoisoned | 05-05 must_haves + `test_batch_dedupe` |
| 10 | CLI-03 | empty | explicit truth — empty/unscannable root → zero-count summary, exit 0 | 05-05 must_haves + `test_batch_empty_root` |
| 11 | CLI-03 | ordering | explicit truth — deterministic sorted walk | 05-05 must_haves + `test_batch_sorted_order` |
| 12 | CLI-03 | idempotency | explicit truth — re-run all known, zero submits, exit 0 | 05-05 must_haves + `test_batch_rerun_known` |
| 13 | CLI-03 | concurrency | explicit truth — no resume/state file anywhere (D-32) | 05-05 must_haves + `test_batch_no_state_file` |
| 14 | CLI-04 | unclassified | **FLAGGED ASSUMPTION** — partial/conflicting/region-mismatched bdmt+MPLS inherits Phase-3 semantics; owner review at UAT | 05-01 §Flagged assumptions |
| 15 | CLI-05 | empty | explicit truth — malformed tag fails version-check before publish | 05-06 must_haves + workflow gate |
| 16 | CLI-05 | encoding | explicit truth — tag semver == pyproject version byte-for-byte | 05-06 must_haves + workflow gate |
| 17 | CLI-06 | unclassified | **FLAGGED ASSUMPTION** — docs correctness bar = strict build + R-05 command fidelity + A1 per-distro wording checked on Ubuntu/Fedora before launch | 05-06 §Flagged assumptions |

Prohibitions (prohibition-probe, authored descriptor-less → dispose flagged-unverified for human review): P1-1/P1-2 in 05-01, P2-1 in 05-02, P3-1/P3-2 in 05-03, P4-1/P4-2 in 05-04, P5-1/P5-2 in 05-05, P6-1/P6-2 in 05-06, P7-1 in 05-07. Canon OWASP-class items (injection, path traversal, secrets hygiene) were canon-referred to `/gsd-secure-phase`, not minted.

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Physical DVD/BD insert scan (`ovid scan --eject`, `--wait` loop) | CLI-01 | CI and this Mac have no loaded optical drive | Owner UAT: insert DVD → scan → expect known/submit + unmount; `--eject` opens tray; record R-D5 macOS BD answer (05-02 human-check) |
| macOS BD-ROM UDF 2.5 mountability | CLI-01 (D-08/R-D5) | Needs the owner's hardware + commercial disc | Insert BD/UHD, `diskutil mount`; expect either successful FolderReader scan or the mount_refused panel with Linux/ARM fix text |
| Live browser `ovid login` round-trip | CLI-01 (R-D2) | Real OAuth provider + production-style CORS | 05-04 human-check: API with `CORS_ORIGINS=https://oviddb.org`; complete GitHub leg; JWT lands 0600; `ovid whoami` shows identity |
| PyPI/GitHub publication side effects | CLI-05 | External permanent state — human authorization required | 05-07 checkpoint:decision (blocking-human), then automated evidence gates |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 60s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
