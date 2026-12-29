# Changelog

All notable changes to OVID are documented in this file.

This project uses [Semantic Versioning](https://semver.org/) in the form `0.MILESTONE.PATCH` during pre-release development. See the [product spec](docs/OVID-product-spec.md) for the versioning scheme.

## [0.5.3] — 2026-12-29

### Security & Hardening
- **API, auth & Dockerfile hardening (#118):** Hardened API security headers (`api/app/middleware.py`), RBAC checks on disc and set routes, SSRF protections in IndieAuth and Mastodon auth flows, OAuth state validation, and non-root `USER ovid` execution in `api/Dockerfile`.
- **`ovid-client` & ARM integration hardening (#117):** Hardened path/device handling, TLS/redirect safety, and input validation across `ovid-client` (`client.py`, `login.py`, `config.py`, disc readers/parsers) and `ovid-arm` (`identify.py`, `identify_ovid.py`, `post_rip.py`).
- **Post-Quantum Cryptography (FIPS 203/204) & CI hardening (#116):** Hardened hybrid snapshot signing v2 (ML-DSA-87 + Ed25519), key rotation, TLS/LAN verification scripts (`verify-pqc-tls.sh`, `verify-pqc-lan.sh`), WireGuard/Rosenpass configs, and release workflow permissions.
- **Web, infrastructure & CI hardening (#115):** Tightened security headers and redirects (`web/next.config.ts`, `web/lib/api.ts`, `js-client/src/client.ts`), Docker Compose/Caddy/Kubernetes (`NetworkPolicy`, non-root `SecurityContext`) manifests, and docs workflow permissions.

### Added & Fixed
- **Web UI NavBar Docs link (#113):** Added a `Docs` link (`https://docs.oviddb.org`) to the Web UI `NavBar` between `Stats` and `GitHub`.
- **Docs & production deployment fixes (#112):** Added required blank lines before Markdown lists for MkDocs rendering across specs and reference docs, defaulted `docker-compose.prod.yml` port bindings to `${OVID_BIND_HOST:-0.0.0.0}` for pre-WireGuard rollouts, and added `--user "$(id -u):$(id -g)"` to `deploy/run_dump.sh` so snapshot cron jobs match host ownership.

## [0.5.2] — 2026-12-20

### Fixed & Changed
- **Python 3.10 compatibility (`ovid-client`, `ovid-arm`, `arm/Dockerfile`):** Lowered `requires-python` to `>=3.10` in both `ovid-client` and `ovid-arm` and added a `tomli>=2.0; python_version < '3.11'` fallback in `ovid.config` so `ovid-client` and `ovid-arm` install natively in the upstream ARM Ubuntu 22.04 / Python 3.10 container and publish multi-arch `ghcr.io/the-artificer-of-ciphers-llc/ovid-arm` images cleanly.

## [0.5.1] — 2026-12-20

### Added & Changed
- **Pre-unmount disc snapshot capture (`arm/identify.py`, `arm/identify_ovid.py`, `arm/pending_queue.py`, #105):** Captured disc structures before ARM unmounts the drive so `OVID_SUBMIT_MODE=auto` and `pending.json` always retain full fingerprint data.
- **Pre-baked `ovid-arm` Docker image & TrueNAS SCALE community app (#106):** Added `arm/Dockerfile` (`ghcr.io/the-artificer-of-ciphers-llc/ovid-arm`), a multi-arch GHCR release job, a Linux Docker Compose example (`deploy/docker-arm/`), and a hosted TrueNAS SCALE 24.10+ community app catalog item (`deploy/truenas/ix-dev/community/ovid-arm/` and `deploy/truenas/custom-app.docker-compose.yaml`).
- **ARM & deployment documentation (#104, #107):** Added complete Diátaxis documentation for ARM quickstart, Linux Docker Compose, TrueNAS SCALE deployment, and the `ovid-arm` reference.

## [0.5.0] — 2026-12-13

### Added & Changed
- **ARM Plugin Phase 1 — Rich OVID job mapping, pending queue & post-rip renamer (#94/#97):** Added full movie, multi-disc set, and TV series episode extraction (`arm/identify_ovid.py`), unknown-disc auto-submission/local pending queue (`arm/pending_queue.py`), and Plex/Jellyfin/Emby post-rip episode & extras renaming (`arm/post_rip.py`).
- **ARM Plugin Phase 2 — `ovid-arm` package, CLI, installer & upstream proposal (#95/#102):** Packaged `ovid-arm` (`arm/pyproject.toml`, `arm/README.md`) with `ovid-arm` CLI (`doctor`, `install`, `uninstall`, `lookup`, `rename`, `pending`), Docker/bare-metal installer, and `docs/arm-upstream-proposal.md`.
- **Cloud-ready Kubernetes deployment stack (#99/#100):** Added Kustomize manifests under `deploy/k8s/` and deployment guide (`docs/kubernetes-deployment.md`).
- **Release packaging & repo polish (#98, #101):** Added `ovid-arm` wheel build, smoke-test, and GitHub Release asset publishing in `.github/workflows/release.yml`, configured GitHub Sponsors (`trek-e`), and standardized `README.md` `Status & Releases` to the last 5 releases.

## [0.4.4] — 2026-12-13

### Added & Changed
- **Single-disc wizard auto-eject (#88/#89):** Automatically eject optical discs when single-disc `ovid scan --wizard` sessions complete (unless `--no-eject` is passed).
- **DVD volume title TMDB search hint (#90/#91):** Added `volume_label()` to `DiscReader`, `ISOReader`, and `DriveReader`, plus `extract_volume_title_hint()` to display `Volume:` in wizard mode and pre-fill the first TMDB search prompt default.
- **Non-TMDB title naming & typing (#92/#93):** Added inline CLI wizard commands (`n # <name>`, `n # doc: <name>`) and `--label-titles` flag for naming and typing non-TMDB titles, plus Web UI `EpisodeMapper` editable `Display Name` and expanded `TITLE_TYPES` and `DiscStructure` formatted `title_type` badges.

## [0.4.3] — 2026-12-13

### Added & Changed
- **TV episode mapping inline UX, alternate-cut detection & layout carry-over (#74, #76, #78):** `c #`/`combine #`/`split #`, `m #`, `x 0 2 4`/`x 3-4`, `#=1-2`, `p same`/`p drop`, `l`/`list`, `u` undo, `r` reset, `?` help, twin-pair alternate-cut detection, Bonus Features Play-All & `±15%` outlier filtering, Disc 1 -> Disc 2+ layout carry-over, `--tv-layout`, and unmapped episode-length title display.
- **Web UI unmapped titles filter & official OAuth brand buttons (#80, #84):** `Show unmapped titles (N)` toggle in `DiscStructure`, `Duration` column + `All`/`Mapped`/`Unmapped` filter in `EpisodeMapper`, official SVG brand buttons (Apple HIG, Google Identity, GitHub, Mastodon — zero emojis) in NavBar & `/settings`, Mastodon account linking, and Apple first-login `display_name` + graceful unconfigured redirect.
- **Tier-2 cascading replication & resiliency safeguards (#81, #83):** `effective_head_seq()`, `sync_tombstones` (Alembic `900000000017`) for Tier-2 cascading rejections, `schema_revision`/`min_schema_revision` pre-flight corruption guard, self-sync `node_id` loop guard, upstream sequence-regression freeze, pagination stall guard, PostgreSQL advisory locking, and 10-node 14-scenario live QA lab (`qa/replication/`).
- **Docs & release pipeline (#82, #85, #86):** Milestone 0.5 (ARM plugin) in `OVID-product-spec.md`, Diátaxis documentation audit, Sign in with Apple setup walkthrough (`docs/apple-signin-setup.md`), and unified `v*` npm publish with skip-existing guard.

## [0.4.2] — 2026-12-13

### Added & Changed
- **TV season/edition prompts, set matching, and inline combine/split (#68, #71):** Upfront TV season prompt, volume-label season/disc hints, improved set filtering/matching, and inline TV episode combine/split with automatic re-cascade in `ovid scan --wizard`.
- **Web UI & README polish (#65, #66, #67):** Added GitHub repository link to the Web UI `NavBar` and `Footer`, added CI/Release/PyPI/npm/Docs/License status badges to `README.md`, and reordered `Status & Releases` in reverse chronological order.
- **PyPI Trusted Publisher & unified release pipeline (#69):** Scoped PyPI Trusted Publishing to the `pypi` GitHub environment, unified releases on `v*` tags, and refreshed `ovid-client` PyPI metadata.

## [0.4.1] — 2026-12-13

### Changed & Improved
- **Multi-disc & TV wizard UX overhaul (#56, #57, #58, #61, #62):** Auto-search sets without redundant prompts, carry forward season, starting episode, and imported slots across discs, support content-type override, capture volume labels (`FolderReader.volume_label()`), re-confirm the edited episode table in a loop with cascading defaults / skip (`s`) / back (`b`), and auto-eject the final disc in multi-disc wizard sessions (`--no-eject` opt-out).
- **Composite / Play-All & bonus documentary filtering (#60, #63):** Tighter 1× (`0.70–1.35×`) and 2× (`1.65–2.35×`) episode duration bands plus chapter/audio structural profile filtering, Play-All / combined-episode detection without shifting individual episodes, and ARM duplicate-episode suppression in `arm/identify_ovid.py`.
- **Admin override & submitter `bad_import` self-correction (#59):** Admin self-approve on disputes, submitter self-revert (`disputed` → `unverified`) with quick reason presets in the Web UI, and owner/admin inline episode editing on `unverified` discs.

## [0.4.0] — 2026-12-12

### Added
- **TV Series Episode-to-Title Mapping (Phase 1, #41):** `season_number`/`episode_start`/`episode_end`/`episode_title` on `disc_titles` (Alembic `900000000014`), `PATCH /v1/disc/{fp}/titles`, CLI `ovid scan --wizard` TMDB season/episode mapper, ARM `SxxEyy` episode output, and Web UI `EpisodeMapper`.
- **Community Edit Voting (Phase 2, #42, ADR-0003):** `disc_votes` table (`900000000015`), `POST/GET /v1/disc/{fp}/vote(s)`, anti-Sybil account age & `/24`/`/48` IP-diversity weighting, automatic `verified`/`disputed` threshold transitions, CLI `ovid vote`, and Web UI `DisputeVoting` + `/disputes` tallies.
- **JavaScript / TypeScript SDK (`@oviddb/client`, Phase 3, #43):** Zero-dependency `js-client/` implementing `OVID-DVD-1`, `OVID-BD-2`, AACS Tier 1, and full REST client with 20 cross-language Python<->JS parity tests (`tests/test_js_parity.py`) and `ovid-client-js-v*` npm publish workflow.
- **Federated Node Mode (`OVID_MODE=federated`, Phase 4, #44, ADR-0004):** `federation_outbox` table (`900000000016`), `POST/GET /v1/federation/outbox`, `sync.py` push-then-pull (`--push-only`, `SYNC_UPSTREAM_TOKEN`), conflict preservation, and `docker-compose.yml` `federated` profile.
- **Tier-2 Post-Quantum Cryptography (Phase 5, #45, ADR-0002):** FIPS 204 `ML-DSA-87 + Ed25519` hybrid detached `.sig.json` signing (`api/app/pqc_signing.py`, `scripts/pqc_sign.py`, OpenSSL 3.5+ in `api/Dockerfile`), CC0 snapshot & GitHub Release `SHA256SUMS.txt` signing, Gate 0 verification in `sync.py --bootstrap`, and `redshirt <-> holodeck` WireGuard + 256-bit PSK + optional Rosenpass templates + `scripts/verify-pqc-lan.sh`.
- **Privacy & CI Hardening (Phase 0, #40):** 90-day `disc_edits.ip_hash` purge (`api/scripts/purge_ip_hashes.py`, `deploy/purge_ip_hashes.sh`), reconciled specs, and `setup-node@v6` upgrade.

## [0.3.0] — 2026-12-08

### Added
- **ADR-0001 `libdvdread` Identity Migration:** `dvdread1-*` primary DVD fingerprint when `libdvdread` is available with `dvd1-*` alias/fallback, `disc_identity_aliases` & `fingerprint_registry` tables, and `scripts/promote_dvdread1.py`.
- **Two-Contributor Verification & Anti-Sybil Gate:** Re-submission to `POST /v1/disc` promotes `unverified` → `verified` (or flags `disputed` on structural/release mismatch); salted HMAC-SHA256 `/24`/`/48` IP-hash cooldowns (`5/hour`, `20/day`).
- **OAuth & Security Hardening (Phase 1 / 4.1):** Confirm-gated nOAuth account linking (`pending_account_links`), `GET /v1/auth/providers`, `POST /v1/auth/link/{provider}`, `DELETE /v1/auth/unlink/{provider}`, opt-in IndieAuth (`OVID_ENABLE_INDIEAUTH`), one-time `?code=` exchange (`POST /v1/auth/exchange`, `HttpOnly` `ovid_session` cookie), Apple `form_post` + DB `OAuthState`, startup key/PEM validation, and Mastodon IP-pinning + domain-scoped placeholder email + AES-256-GCM encrypted `client_secret`.
- **Redis-Backed Multi-Worker Rate Limiting:** `slowapi` backed by Redis (`REDIS_URL`) across `gunicorn -w 4` workers with fail-open degradation (`500/min` auth, `100/min` anonymous, `20/min;300/hour` auth writes).
- **Multi-Disc Sets (Phase 2):** `disc_sets` table, `POST/GET/PATCH /v1/set`, sibling disc summaries on lookup, Web UI `/sets` and `/set/[id]`, and CLI wizard set support.
- **Chapter Names & `bdmt` (Phase 3):** `disc_chapters` table, MPLS chapter timestamps, `bdmt_*.xml` title extraction, Web UI chapter display/editor, and additive normalized `titles` in `ovid fingerprint --json`.
- **Sync & Mirror Hardening (Phase 4):** Normative Sync Protocol v1 (`docs/sync-spec.md`), atomic 3-gate `sync.py --bootstrap`, weekly NDJSON snapshots + monthly scrubbed `pg_dump`, and `snapshots.oviddb.org` Caddy origin.
- **Tier-1 Post-Quantum Cryptography (`ADR-0002`):** `HS384` JWTs, `python:3.12-slim-trixie` + `nginx` OpenSSL 3.5+ (`X25519MLKEM768`) + ECDSA P-384 SAN cert, `caddy:2.10-alpine`, and `deploy/backup_db.sh` (`age` hybrid ML-KEM-768).
- **CLI Scanner (`ovid-client` 0.3.0):** `ovid scan` (auto mode with `POST /v1/disc/register` fallback for untitled discs, `--wizard`, `--batch`, `--wait`, `--drive`, `--eject`, `--json`, `--dry-run`, `unparseable_bd` exit 16), `ovid login`/`logout`/`whoami`, 0600 TOML config (`~/.config/ovid/config.toml`), and 429 `Retry-After` backoff.
- **Web UI Completeness (Phase 6):** Multi-provider login menu (GitHub, Google, Apple, Mastodon), clickable `DiscCard` links, direct fingerprint & UPC lookup, inline metadata editing (`PATCH /v1/disc/{fp}`), dispute flagging (`POST /v1/disc/{fp}/dispute`), `/sets` & `/set/[id]` pages, and actor display in Edit History.
- **Load Testing & ARM Hardening:** Locust `smoke`/`load`/`stress` profiles (`loadtest/locustfile.py` + `.github/workflows/loadtest.yml`), `arm/entrypoint_wrapper.sh` `0.3.0` wheel + original-script contract guard, and UHD support in `arm/identify_ovid.py`.
- **Catalog Statistics (`GET /v1/stats` & `/stats`):** Privacy-preserving aggregate catalog counts (distinct movies, TV shows, specials, discs, sets, titles, tracks, chapters, edits), format/status breakdowns, and lookup hit counters (`total_lookups`, `disc_lookups`, `disc_lookup_hits`, `upc_lookups`).
- **Double-Sided DVD & Disc Label Support:** End-to-end `disc_side` (`1` = Side A, `2` = Side B), `aspect_ratio` (`4:3`/`16:9`), and `disc_label` fields across CLI IFO parsing, API (`POST`/`PATCH`/`GET /v1/disc`, `/v1/set/{id}`), Sync Protocol v1 (`sync.py`), and Web UI badges/editors, plus `release_title` & `release_year` on set detail responses.
- **Sequential Multi-Disc Wizard & `ovid eject`:** `ovid scan --wizard` ejects after each disc in multi-disc sets (including BD+DVD combo packs) and prompts for the next disc in sequence; standalone `ovid eject` command (`--drive`) and `TMDB_ACCESS_TOKEN` Bearer auth support.
- **Hybrid DVD-Audio Auto-Detection:** Discs containing both `AUDIO_TS` and `VIDEO_TS` are automatically fingerprinted from `VIDEO_TS` as standard DVDs without failing as data discs.
- **TMDB `/search/multi` & OVID Fuzzy/Multi-Token Search:** CLI and Web UI support movie + TV series TMDB search (`movie:<id>`, `tv:<id>`, or TMDB URLs) and OVID multi-token + trigram/fuzzy search across `/v1/search` and `/v1/set`.
- **Web UI Set Editor:** Inline Edit Set Details (`edition_name`, `total_discs`) on `/set/[id]` and `tv_series` TMDB `/tv/` links on `/disc/[fingerprint]`.

### Fixed
- **macOS & Linux Optical Drive Reliability:** Existing `/Volumes/...` mount reuse, spin-up retry polling, `--drive --wait` support, Homebrew `libdvdread.dylib` auto-discovery, TCC Removable Volumes guidance, and Linux `mount`/`blkid` media detection.
- **Release & CI Hardening (PR #37):** Added `main()` entry point in `ovid/cli.py`; gated `pypi` workflow job to `ovid-client-v*` tags with `skip-existing: true`; fixed macOS `universal2` PyInstaller build (`--no-binary=charset-normalizer`, `--hidden-import ovid.readers.base`); fixed `web/Dockerfile` & `NEXT_PUBLIC_API_URL` empty-string fallback; added IndieAuth callback IP-pinning, `escape_like` search hardening, `PATCH /v1/set` & `PATCH /v1/disc` edge cases, and `AuthHardeningMiddleware` `204`/`no-store` + `303` browser redirect behavior.

### Breaking Changes
- `OVID_ENV` is now a required environment variable (`development` or `production`) — the API refuses to boot if unset or invalid (`production` disables the localhost redirect bypass).

### Removed
- Retired legacy `POST /v1/disc/{fingerprint}/verify` endpoint in favor of two-contributor proof-of-possession re-submission to `POST /v1/disc`.

## [0.2.0] — 2026-04-04

**Soft Launch** — `oviddb.org` live with Blu-ray/UHD fingerprinting, initial Next.js Web UI, five OAuth providers, initial sync/mirror protocol, rate limiting, dispute resolution, and ARM integration.

### Added

#### Blu-ray & UHD Fingerprinting (`ovid-client`)
- `OVID-BD-2` structural fingerprint algorithm (`bd2-*`/`uhd2-*`) with AACS key-file Tier 1 (`bd1-aacs-*`/`uhd1-aacs-*`) support.
- Pure-Python MPLS binary parser and case-insensitive `BDMV` folder reader.
- Obfuscation playlist filtering (< 60 s) with Tier-1 fallback when all playlists are short.

#### OAuth & API Enhancements
- Google OAuth and Mastodon OAuth (dynamic client registration) login/callback endpoints.
- Apple Sign-In JWKS verification and shared `finalize_auth()` convergence flow.
- `GET /v1/disc/upc/{upc}`, `GET /v1/disc/disputed`, `POST /v1/disc/{fingerprint}/resolve`, `GET /v1/disc/{fingerprint}/edits`, and `submitted_by` tracking.
- Initial `slowapi` rate limiting (`429` with `Retry-After`).

#### Sync, Web UI, ARM & Production Deployment
- Initial `/v1/sync/head`, `/v1/sync/diff`, `/v1/sync/snapshot`, `scripts/sync.py`, and `OVID_MODE=mirror` read-only middleware (HTTP `405` on mutating requests).
- Next.js Web UI (`web/`): disc search, disc detail pages, OAuth login flows, fingerprint JSON upload, `/disputes`, and `/settings`.
- ARM Docker shim (`arm/identify.py`, `arm/identify_ovid.py`, `arm/entrypoint_wrapper.sh`, `arm/start_arm_container.sh`).
- Public production deployment on `oviddb.org` and `api.oviddb.org` via Cloudflare `Full (strict)` TLS and Let's Encrypt ECDSA certs.

## [0.1.2] — 2026-04-02

### Fixed
- Release packaging and `ovid-client` foundation polish.

## [0.1.1] — 2026-04-02

### Fixed
- CI/CD: Upgraded all GitHub Actions to Node 24 versions, fixed Docker image name casing for GHCR push, and excluded Docker build records from artifact downloads.

## [0.1.0] — 2026-04-02

**Foundation & Core Pipeline** — Initial release proving the end-to-end OVID pipeline (`OVID-DVD-1` fingerprinting, FastAPI CRUD + search, GitHub/Apple/IndieAuth auth, CLI `fingerprint`/`lookup`/`submit`, PostgreSQL + Alembic schema, and initial docs/tests).

[0.5.3]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.4.4...v0.5.0
[0.4.4]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.1.0
