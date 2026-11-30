# v0.3.0 Port Log

> Running log for the port of the v0.3.0 (`develop`) milestone onto the canonical
> `origin/main` (v0.2.0) trunk, per `DIVERGENCE-2026-11-30.md`. One entry per area.

## Setup — 2026-11-30

- Branch `v0.3.0-port` cut from `origin/main` @ `e291837` (v0.2.0 tip).
- `.planning/` re-plant (divergence procedure step 1) still pending — this branch
  currently carries v0.2.0's `.planning/` tree unchanged.

## Area A — disc sets (Phase 02) — **already subsumed; nothing ported**

**Finding: the divergence report's overlap map is stale for this area.** It lists
disc sets as having no v0.2.0 counterpart ("Port wholesale"), but origin/main
already re-integrated the entire feature on 2026-07-07:

- `f2c7a20 feat: re-integrate multi-disc-set support onto main` — full port of the
  gsd/phase-02 lineage (API, migration, client, CLI, web), conflicts resolved to
  keep main's newer alias-aware resolve/anti-echo/savepoint logic.
- `63d9417 feat: re-integrate chapter-name support onto main` — Area B likewise.
- Follow-up hardening **on main only**, which a wholesale port from develop would
  have rolled back:
  - `f97c398` status-gated sibling redaction (shared `redact_sibling_summary` in
    `disc_identity.py`, replacing develop's local `_build_sibling_summary`) +
    stacked `AUTH_WRITE_LIMIT` write ceiling on `create_set`
  - `a90f141` / `d8509ee` / `2044960` — D-01/D-02/D-03 UI primitives, a11y, and
    `react-hooks/set-state-in-effect` fixes on SetSearchInput/SiblingDiscs/SubmitForm

**Verification (file-by-file diff, origin/main vs origin/develop):**

| Phase-02 deliverable | origin/main status |
|---|---|
| `/v1/set` create/get/search + router registration (`routes/set.py`, `main.py`) | present, + AUTH_WRITE_LIMIT ceiling |
| submit/lookup set integration: implicit creation (D-01), explicit linking, slot-uniqueness 409 (`IntegrityError`), `disc_number<=total_discs` guard, nested `disc_set` in lookup (`_build_disc_set_nested`) | present, on newer alias-aware submit path |
| migration `900000000004_add_disc_set_number_unique` | present, renumbered `900000000008`, re-chained after `900000000007` |
| `search_sets`/`create_set` (`ovid-client/client.py`) + CLI set-membership prompt (`cli.py`) | present (identical) |
| web: `SetSearchInput`, `SiblingDiscs`, SubmitForm set toggle, detail-page siblings, `lib/api.ts` set types | present, newer (primitives/a11y) |
| `test_disc_sets.py`, `test_client_sets.py` | byte-identical on both lines |

Develop-only deltas in shared files belong to **other** areas, not Area A:
`SyncDiscSetRecord`/`SyncHeadCounts` schemas → Area C (sync); `--region`/BD CLI
payload code → Area B; auth/device-flow code → Area D.

**Disposition: no code changes.** Area A's gate is the green-suite baseline on
`v0.3.0-port` (below), which includes main's disc-set tests (`test_disc_sets.py`,
set-integration cases in `test_disc_submit.py`/`test_disc_lookup.py`,
`test_client_sets.py`, web submit/detail set tests) plus v0.2.0's own regression
suites (aliases, dvdread1 promotion, BD fingerprints).

### Environment fixes needed to run the suites on this branch

1. **`starlette` 1.0 drift (env, no repo change):** the shared root `.venv` had
   starlette 1.0.0 (fastapi pins `starlette>=0.46` with no upper bound);
   downgraded to 0.52.1 in the venv.
2. **`api/pytest.ini` filterwarnings crash (repo change, committed):** the
   v0.2.0 filter for the starlette testclient deprecation names category
   `starlette.exceptions.StarletteDeprecationWarning`, which exists in **no**
   resolvable starlette (absent in 0.52.1 and 1.0.0) — pytest aborted at startup
   with `AttributeError` while resolving the filter, blocking the whole suite.
   Fix: category widened to generic `Warning` (message regex + module anchor
   unchanged, so the suppression still only matches that warning at the
   fastapi.testclient site). CI is equally exposed since requirements.txt leaves
   starlette unpinned; recommend cherry-picking this onto main.

**Suite results on `v0.3.0-port` @ e291837 (2026-11-30):**
- ovid-client: **266 passed, 16 skipped** (incl. `test_client_sets.py`)
- web (vitest): **99 passed / 7 files** (incl. submit + disc-detail set tests)
- api: **461 passed** (incl. `test_disc_sets.py`, set-integration cases in
  `test_disc_submit.py`/`test_disc_lookup.py`, and v0.2.0's own regression
  suites: aliases, dvdread1-promotion, BD fingerprints) — after the
  `pytest.ini` fix above

**Area A gate: PASSED — no code ported (none needed); green baseline established.**
