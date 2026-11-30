# Requirements: OVID v0.3.0 — Beta to Public Launch

**Defined:** 2026-04-04
**Core Value:** When a disc is inserted, OVID identifies it by structure and returns the full disc layout so ripping tools know what's on the disc.

## v1 Requirements

Requirements for the 0.3.0 milestone. Each maps to roadmap phases.

### Security Hardening

- [x] **SEC-01**: Auth flow uses authorization code exchange or HttpOnly cookie instead of JWT in URL query params
- [x] **SEC-02**: Mastodon domain validation prevents DNS rebinding attacks (pin resolved IP)
- [x] **SEC-03**: JWT secret key validated at startup (length >=32 bytes, entropy check)
- [x] **SEC-04**: Apple Sign-In private key validated at startup with clear error on misconfiguration
- [x] **SEC-05**: OAuth client secrets never included in API error responses
- [x] **SEC-06**: Apple Sign-In works end-to-end in production (fix 501)

### Bug Fixes

- [x] **BUG-01**: Mastodon placeholder email includes instance domain to prevent collision (format: `mastodon_{domain}_{account_id}@noemail.placeholder`)
- [x] **BUG-02**: Disc status transitions validated against allowed state machine (unverified->verified, unverified->disputed, disputed->verified, disputed->unverified)
- [x] **BUG-03**: Mastodon dynamic registration uses ON CONFLICT or advisory lock to prevent race condition
- [x] **BUG-04**: Disc submission catches specific exceptions (IntegrityError, ValidationError) instead of bare Exception
- [x] **BUG-05**: Mastodon OAuth client cache has expiry mechanism (expires_at + cleanup job)

### Infrastructure

- [x] **INFRA-01**: Redis 7 added to Docker Compose stack
- [x] **INFRA-02**: Rate limiting migrated from in-memory to Redis-backed storage (slowapi storage_uri)
- [x] **INFRA-03**: Rate limiting degrades gracefully (permit all requests) if Redis is unavailable
- [x] **INFRA-04**: Redis not required in development (fallback to memory:// when REDIS_URL unset)

### Multi-Disc Sets

- [x] **SET-01**: `POST /v1/set` creates a disc set record (release_id, edition_name, total_discs)
- [x] **SET-02**: `GET /v1/set/{set_id}` returns set with all member discs
- [x] **SET-03**: `POST /v1/disc` accepts optional `disc_set_id`, validates disc_number <= total_discs
- [x] **SET-04**: `GET /v1/disc/{fingerprint}` includes sibling discs when part of a set
- [x] **SET-05**: `disc_sets` table gets `seq_num` column for sync feed parity
- [x] **SET-06**: Web UI disc detail page shows sibling discs in a set
- [x] **SET-07**: Web UI submission form has multi-disc toggle revealing disc number and set fields
- [x] **SET-08**: CLI `ovid submit` wizard prompts for set membership when disc_number > 1

### Chapter Names

- [x] **CHAP-01**: New `disc_chapters` table (disc_title_id, chapter_index, name, start_time_secs) with unique constraint on (disc_title_id, chapter_index)
- [x] **CHAP-02**: `ChapterResponse` and `ChapterCreate` Pydantic schemas
- [x] **CHAP-03**: `POST /v1/disc` accepts chapter data in title submissions (default empty list, backward-compatible)
- [x] **CHAP-04**: `GET /v1/disc/{fingerprint}` returns chapter data eagerly loaded with titles
- [x] **CHAP-05**: Sync feed schemas include chapter data so mirrors stay current
- [x] **CHAP-06**: Web UI disc detail page shows chapter names under each title when present
- [x] **CHAP-07**: Web UI submission form has optional chapter name entry per title (expandable section)
- [x] **CHAP-08**: CLI `ovid submit` wizard offers optional chapter name step
- [x] **CHAP-09**: Blu-ray fingerprinting extracts MPLS chapter timestamps (start_time_secs) during scan
- [x] **CHAP-10**: Blu-ray fingerprinting parses `bdmt_*.xml` for disc title and title names when present

### Sync and Mirror Hardening

- [x] **SYNC-01**: Snapshot generation script produces NDJSON + gzip + SHA-256 checksum file
- [x] **SYNC-02**: `/v1/sync/snapshot` returns URL to latest snapshot with metadata (seq, size, record_count, sha256)
- [x] **SYNC-03**: New mirrors bootstrap from snapshot before pulling diffs
- [x] **SYNC-04**: Diff sync verifies monotonic sequence numbers and rejects out-of-order records
- [x] **SYNC-05**: Sync daemon retries with exponential backoff on transient failures
- [x] **SYNC-06**: All sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06)
- [ ] **SYNC-07**: Snapshots hosted at snapshots.oviddb.org (static file serving) — *code shipped; live URL pending owner UAT Gap 1 (edge cutover, 04-HUMAN-UAT.md)*
- [x] **SYNC-08**: Monthly CC0 database dump published (PostgreSQL dump + NDJSON)

### CLI Scanner Tool

- [ ] **CLI-01**: `ovid scan /dev/sr0` (or mount path) — auto mode: mount, fingerprint, check OVID, auto-submit structure if miss
- [ ] **CLI-02**: `ovid scan --wizard /dev/sr0` — guided mode: prompt for TMDB match, edition name, disc number before submit
- [ ] **CLI-03**: `ovid scan --batch /path/to/isos` — batch mode: scan folder of ISOs, submit all misses in one run
- [ ] **CLI-04**: Auto mode extracts bdmt_*.xml disc title and MPLS chapter timestamps when available
- [ ] **CLI-05**: `ovid-client` published to PyPI under the name `ovid-client`
- [ ] **CLI-06**: Platform-specific install docs for macOS (Homebrew deps) and Linux (apt/dnf deps)

### Web UI Completeness

- [ ] **WEB-01**: All features surfaced on www.oviddb.org (functional, not polished)
- [ ] **WEB-02**: Manual disc lookup by fingerprint or title search
- [ ] **WEB-03**: Edit/correct existing disc entries (authenticated)
- [ ] **WEB-04**: Dispute resolution: flag a disc entry, moderator resolves with audit trail
- [ ] **WEB-05**: Set management: create set, view set, link discs to set
- [ ] **WEB-06**: Chapter name display and entry
- [ ] **WEB-07**: Provider linking/unlinking in account settings
- [ ] **WEB-08**: Full submission flow with all new fields (set membership, chapters, bdmt metadata)
- [ ] **WEB-09**: Edit history visible on disc detail page (who changed what, when)

### Performance

- [ ] **PERF-01**: k6 load test suite (smoke, load, stress scenarios) in repository
- [ ] **PERF-02**: API responds <=500ms at p95 under 100 concurrent users
- [ ] **PERF-03**: Load test integrated into release checklist (manual or CI)

### Documentation

- [ ] **DOC-01**: Self-hosted getting-started guide (`docs/self-hosting.md`)
- [ ] **DOC-02**: Sync protocol specification (`docs/sync-spec.md`)
- [ ] **DOC-03**: Moderation guide (`docs/moderation.md`)
- [ ] **DOC-04**: Data dump format reference (`docs/dump-format.md`)
- [ ] **DOC-05**: Governance model (`docs/governance.md`)
- [ ] **DOC-06**: Data licensing explainer / CC0 FAQ (`docs/data-license.md`)

### Launch

- [ ] **LAUNCH-01**: Database seeded to >=500 real disc entries
- [ ] **LAUNCH-02**: Public announcement drafted for GitHub, ARM forums, r/DataHoarder, Doom9
- [ ] **LAUNCH-03**: Announcement posted to all channels

## v2 Requirements

Deferred to v0.4.0 or later. Tracked but not in current roadmap.

### Community Governance

- **GOV-01**: Community voting on conflicting disc entries (MusicBrainz edit-voting model)
- **GOV-02**: Trusted contributor tier with elevated permissions
- **GOV-03**: Gamification / reputation system

### Extended Format Support

- **FMT-01**: TV series disc entries with episode-to-title mapping
- **FMT-02**: JavaScript/Node client library published to npm
- **FMT-03**: Federated node mode (local writes + upstream submission)

### Auth Expansion

- **AUTH-01**: Email + password account creation
- **AUTH-02**: Password reset via email link
- **AUTH-03**: Email verification flow

### Advanced Enrichment

- **ENRICH-01**: PGS/VobSub AI OCR community tool for chapter name extraction
- **ENRICH-02**: DVD menu capture via libdvdnav for chapter names (power users)
- **ENRICH-03**: HandBrake --scan --json integration for ARM pre-population

## Out of Scope

| Feature | Reason |
|---------|--------|
| Storing video content or disc images | Legal liability; metadata database only |
| Replacing TMDB/OMDb for movie metadata | OVID handles disc identity; existing APIs handle movie details |
| LaserDisc, VHS, HD-DVD support | Small audience; focus on DVD/BD/UHD first |
| Consumer movie browsing UI | OVID is infrastructure for tools like ARM |
| DRM circumvention or key storage | Explicitly excluded for legal reasons |
| Visual UI polish for 0.3.0 | Functional completeness first; polish in 0.4.0+ |
| C libs bundled into the PyPI wheel; dmg/deb/rpm/AppImage formats | Wheel stays pure-Python; standalone PyInstaller tar.gz binaries attach to GitHub Releases in Phase 5 (D-38/D-42) — broader binary-format breadth deferred (D-42) |
| BD-J menu capture for chapter names | Requires Java runtime; not automatable |

## Traceability

Which phases cover which requirements. Updated during roadmap creation.

| Requirement | Phase | Status |
|-------------|-------|--------|
| SEC-01 | Phase 1 | Complete |
| SEC-02 | Phase 1 | Complete |
| SEC-03 | Phase 1 | Complete |
| SEC-04 | Phase 1 | Complete |
| SEC-05 | Phase 1 | Complete |
| SEC-06 | Phase 1 | Complete |
| BUG-01 | Phase 1 | Complete |
| BUG-02 | Phase 1 | Complete |
| BUG-03 | Phase 1 | Complete |
| BUG-04 | Phase 1 | Complete |
| BUG-05 | Phase 1 | Complete |
| INFRA-01 | Phase 1 | Complete |
| INFRA-02 | Phase 1 | Complete |
| INFRA-03 | Phase 1 | Complete |
| INFRA-04 | Phase 1 | Complete |
| SET-01 | Phase 2 | Complete |
| SET-02 | Phase 2 | Complete |
| SET-03 | Phase 2 | Complete |
| SET-04 | Phase 2 | Complete |
| SET-05 | Phase 2 | Complete |
| SET-06 | Phase 2 | Complete |
| SET-07 | Phase 2 | Complete |
| SET-08 | Phase 2 | Complete |
| CHAP-01 | Phase 3 | Complete |
| CHAP-02 | Phase 3 | Complete |
| CHAP-03 | Phase 3 | Complete |
| CHAP-04 | Phase 3 | Complete |
| CHAP-05 | Phase 3 | Complete |
| CHAP-06 | Phase 3 | Complete |
| CHAP-07 | Phase 3 | Complete |
| CHAP-08 | Phase 3 | Complete |
| CHAP-09 | Phase 3 | Complete |
| CHAP-10 | Phase 3 | Complete |
| SYNC-01 | Phase 4 | Complete |
| SYNC-02 | Phase 4 | Complete |
| SYNC-03 | Phase 4 | Complete |
| SYNC-04 | Phase 4 | Complete |
| SYNC-05 | Phase 4 | Complete |
| SYNC-06 | Phase 4 | Complete |
| SYNC-07 | Phase 4 | Pending (owner UAT Gap 1) |
| SYNC-08 | Phase 4 | Complete |
| CLI-01 | Phase 5 | Pending |
| CLI-02 | Phase 5 | Pending |
| CLI-03 | Phase 5 | Pending |
| CLI-04 | Phase 5 | Pending |
| CLI-05 | Phase 5 | Pending |
| CLI-06 | Phase 5 | Pending |
| WEB-01 | Phase 6 | Pending |
| WEB-02 | Phase 6 | Pending |
| WEB-03 | Phase 6 | Pending |
| WEB-04 | Phase 6 | Pending |
| WEB-05 | Phase 6 | Pending |
| WEB-06 | Phase 6 | Pending |
| WEB-07 | Phase 6 | Pending |
| WEB-08 | Phase 6 | Pending |
| WEB-09 | Phase 6 | Pending |
| DOC-01 | Phase 7 | Pending |
| DOC-02 | Phase 7 | Pending |
| DOC-03 | Phase 7 | Pending |
| DOC-04 | Phase 7 | Pending |
| DOC-05 | Phase 7 | Pending |
| DOC-06 | Phase 7 | Pending |
| PERF-01 | Phase 8 | Pending |
| PERF-02 | Phase 8 | Pending |
| PERF-03 | Phase 8 | Pending |
| LAUNCH-01 | Phase 8 | Pending |
| LAUNCH-02 | Phase 8 | Pending |
| LAUNCH-03 | Phase 8 | Pending |

**Coverage:**
- v1 requirements: 68 total
- Mapped to phases: 68
- Unmapped: 0

---
*Requirements defined: 2026-04-04*
*Last updated: 2026-04-04 after roadmap creation*
