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

## Area B — chapter names + bdmt (Phase 03) — **partially subsumed; client gap grafted**

**Subsumed by main already** (`63d9417` + follow-ups): the entire API layer
(DiscChapter model + renumbered migration `900000000009`, ChapterResponse/
ChapterCreate, chapter persistence + eager-loaded lookup, sync payload), the
web layer (ChapterEditor incl. `7fa7dc5` time-validation fix, ChapterList incl.
`a90f141` token migration, DiscStructure/SubmitForm integration — all newer
than develop's copies), `ifo_parser` chapter timestamps, `test_chapter_schemas.py`,
and DVD/BD chapter population through main's normalization layer
(`disc_structure.normalize_*` → `submission.build_submit_payload`).

**Genuine develop-only delta grafted** (Phase-03/04 gap closure, CHAP-10 /
IN-01 / IN-02 / IN-03 — re-expressed for main's normalization architecture
instead of develop's dropped cli builders):

| File | Change |
|---|---|
| `ovid-client/src/ovid/bdmt_parser.py` | adopt develop's 03-04 version: scoped `di:discinfo/di:title/di:name` lookup w/ fallback (IN-03), per-title `title_names` map (CHAP-10), region-C default `spa` (IN-02). Main's copy was byte-identical to pre-03-04, adopted wholesale with its 15 tests. |
| `ovid-client/src/ovid/mpls_parser.py` | `mpls_name` trailing-defaulted field (fingerprint-neutral) |
| `ovid-client/src/ovid/bd_disc.py` | stamp `mpls_name` at parse time; **retain `reader` on BDDisc** (see defect note) |
| `ovid-client/src/ovid/disc_structure.py` | `normalize_bd_disc(bd_disc, region_code)`: bdmt read (D-08 silent skip), per-title `display_name` via case-insensitive `mpls_name` match truncated to 200 (String(200)), `NormalizedDiscStructure.disc_label` (String(100)) + `region_code` |
| `ovid-client/src/ovid/submission.py` | emit `disc_label` / `region_code` (API already consumes both) |
| `ovid-client/src/ovid/cli.py` | `--region {A,B,C}` option on submit (D-09) |
| tests | +6: display_name matching/truncation/case-insensitivity, disc_label, region pass-through, no-bdmt silent skip, wizard `--region` flag leg, mpls_name exposure + structural fingerprint-stability proof |

**Defect fixed during port (latent in develop):** develop's CHAP-10 read
`bd_disc.reader.meta_path()`, but `BDDisc` never exposed `reader` — on real
discs the lookup died in the `except AttributeError` silent-skip, so bdmt names
could never land in a real payload; develop's tests only passed because their
fixtures manually attached a `MagicMock` reader. Fixed properly: `BDDisc` now
retains the `BDFolderReader` (`close()` is a no-op for folder access, so path
helpers stay valid), and the wizard-flag test drives a **real** `BDDisc`.

**Fingerprint stability:** `build_bd_canonical_string` reads playlists
field-by-field (no `asdict` anywhere in `src/`), and the new test proves the
canonical string is byte-identical with `mpls_name` stripped — the field
cannot reach the hash. (Develop's test pinned a fingerprint captured on its own
fixture/pipeline; not portable to main's reworked `bd_fingerprint`, replaced
with the structural proof.)

**API/web: zero changes** — main already consumes `display_name`,
`disc_label`, `region_code` end-to-end (model columns, submit, lookup response,
sync feed); the client was simply never sending them.

**Suite results after Area B graft (2026-11-30):** api **461 passed**,
ovid-client **276 passed / 16 skipped** (+6 new), web **99 passed**.

**Area B gate: PASSED.**

## Area C — sync protocol & mirrors (Phase 04) — **ported wholesale**

**Disposition: port (as the divergence report predicted — no v0.2.0 counterpart
beyond the shared baseline).** Verified first: `api/app/routes/sync.py`,
`api/app/sync.py`, `api/scripts/sync.py`, `api/tests/test_sync*.py` were
**byte-identical** between origin/main and develop's pre-Phase-04 tree, and
migrations `900000000001/900000000002` are shared — so the Phase-04 range diff
(`9e30b6d..a7be720`) applied with `-3` cleanly across 20 files.

- server: head `protocol_version` (D-21) + row-count parity `counts` (D-18),
  snapshot `generated_at` (D-14), nested `disc_set` record (D-14/SYNC-06 —
  the schemas/sync deltas earlier parked here from the Area A/B scans)
- daemon: resumable Range/If-Range download + 14-day staleness gate,
  install-uuid UA + dead-man pings, drift-freeze (K=3, `--unfreeze`),
  monotonic-seq drop guard, protocol refusal, rejected-disc local delete,
  disc_set apply validation + bare-id missing-payload guard
- dumps: keyset-batched weekly dump `api/scripts/dump_cc0.py` (latest symlink,
  retention, dead-man ping, host cron wrapper `deploy/run_dump.sh`); legacy
  `scripts/dump_cc0.py` + `.github/workflows/cc0-dump.yml` retired (04-08)
- infra/docs: snapshots Caddy origin + compose service (`deploy/Caddyfile`),
  nginx vhost artifact, normative v1 spec `docs/sync-spec.md`

Only conflict: `docs/deployment.md` port-table — merged main's Staging column
with the new Snapshots (Caddy) row. Compose files merged cleanly but carry
main's ARM-era content + develop's snapshots service; spot-checked.

**Suite results:** api **519 passed** (+54: bootstrap/dump/daemon/sync),
client 276/16 skip (untouched), web 99. **Area C gate: PASSED.**

## Area D — security deltas (Phase 01 audit findings) — **check-first; 1 of 3 ported**

Per the report: for each 01-sec finding, check origin/main FIRST; port only
genuinely-missing mitigations.

| Finding | Main status | Disposition |
|---|---|---|
| **T-1-01** rate limiter Redis-outage degradation | **Covered (superset).** Main's `rate_limit.py` has `swallow_errors`/`in_memory_fallback_enabled` gated on `REDIS_URL`, a bounded `FALLBACK_LIMIT`, and an import-time multi-worker-without-Redis guard — strictly beyond develop's unconditional flags. | no port |
| **T-1-07** Mastodon DNS-rebinding pinning | **Genuinely missing.** Ported: `validate_mastodon_domain` → `(domain, ip)` (pinned IP = first resolver answer, dual-stack-validated — kept main's AUTH-05 `getaddrinfo` body, NOT develop's older `gethostbyname`); registration POSTs to the pinned IP with `Host`/`sni_hostname` carrying the domain; login stores `mastodon_ip` in session; callback token-exchange + verify_credentials reuse it (pre-pin sessions keep old behavior until expiry; popped after use); `get_or_register_client` re-validates-and-pins when called without a pin. Tests adapted to main's dual-stack `_gai` mock: registration targets pinned IP w/ exactly one resolution, callback reuses session pin, no-pin re-validation. | **ported** |
| **T-1-10** state-machine on submit auto-verify/auto-dispute | **Covered (better structure).** Main's `verification.py` IS the state machine (LEGAL_TRANSITIONS; sole-writer `flag_dispute` refuses verified; `verify()` no-ops terminal; submit honors both return values — "never a silent flip"). Develop's inline `_validate_status_transition` calls were the weaker expression of the same invariant on its older flow. | no port |

Also checked: develop's "error sanitization" (LO-02) is already on main
(LO-02 comments + no-reflection tests in `mastodon.py`/`routes.py`).

**Suite results after Area D:** api **519 passed** (+4), client 276/16 skip,
web 99. **Area D gate: PASSED.**

## Status

**All four areas (A–D) complete.** `.planning/` re-plant done (step 1):
v0.3.0 PROJECT/REQUIREMENTS/ROADMAP + phases/01..04 + DIVERGENCE doc taken
from develop onto main's tree; STATE.md reconciled (v0.2.0 Phases 1–7
recorded as shipped on main; divergence blocker → Resolved). Phase-4
verification digest re-issued on the port tree (`verification status` →
passed; drift = 7 shared-surface files, all core artifacts byte-identical;
api 519 green at re-issue).

Remaining: SYNC-07 + the 4 owner UAT gaps (04-HUMAN-UAT.md § Gaps) — live
edge/crontab/rehearsal/rotation steps, now targeting the v0.2.0-era staging
deployment the port branch descends from.

**MERGED 2026-11-30:** `v0.3.0-port` → main via **PR #4** (`f558e85`); the
`pytest.ini` unblock landed independently first as **PR #3** (`e6bd658`), so
`v0.3.0-port` merged CLEAN. Trunk verified green post-merge: api 519 / client
276+16skip / web 99. Local `main` reset to origin (was stale d75ad90).
