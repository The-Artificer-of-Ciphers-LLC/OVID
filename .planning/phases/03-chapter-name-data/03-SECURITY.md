---
phase: "03"
slug: "chapter-name-data"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-11-29"
---

# Phase 03 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

Registers authored at plan time in `03-01-PLAN.md`, `03-02-PLAN.md`, `03-03-PLAN.md` (`<threat_model>`).
Verified 2026-11-29 at ASVS L1 (grep-depth) against the implemented code.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| client → API `POST /v1/disc` | Untrusted chapter data in submit request body | chapter index/name/time — public CC0 metadata |
| API → database | Chapter data written to `disc_chapters` table | validated ORM objects |
| disc filesystem → parser | Untrusted XML and binary data from disc images | bdmt XML, IFO/MPLS binary structures |
| parser → CLI payload | Extracted metadata enters submit pipeline | parsed chapter/title metadata |
| user input → ChapterEditor | User-entered chapter names and times in browser | untrusted free-text |
| ChapterEditor → API | Chapter data sent in submit request | request body JSON |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-03-01 | Tampering | ChapterCreate schema (api) | medium | mitigate | `api/app/schemas.py:86-88` — `chapter_index ge=1`, `name max_length=200`, `start_time_secs ge=0`; SQLAlchemy parameterized queries. Tests: `test_chapter_schemas.py` (17) green | closed |
| T-03-02 | Denial of Service | submit_disc route | medium | mitigate | `api/app/routes/disc.py:540-544` — >999 chapters/title rejected 400 before DB writes. Test: `TestDiscSubmitChapters::test_submit_too_many_chapters` green | closed |
| T-03-03 | Spoofing | ChapterCreate.name | low | accept | User-contributed CC0 metadata; React auto-escapes on display (see T-03-09) | closed — accepted |
| T-03-04 | Information Disclosure | ChapterResponse | low | accept | Chapter data is public CC0 metadata; no PII | closed — accepted |
| T-03-05 | Denial of Service | bdmt_parser.py | medium | mitigate | `ovid-client/src/ovid/bdmt_parser.py:89` — `except (ET.ParseError, OSError)` → None; ElementTree does not expand external entities by default. Tests: `test_bdmt_parser.py` green | closed |
| T-03-06 | Tampering | ifo_parser.py | medium | mitigate | `ovid-client/src/ovid/ifo_parser.py:317-318` — chapter parse wrapped in `except (struct.error, IndexError, ValueError)`; `decode_bcd_time` clamps invalid nibbles. Tests: `test_ifo_parser.py` green | closed |
| T-03-07 | Denial of Service | bdmt_parser.py | low | accept | Oversized bdmt XML — real discs are <10KB | closed — accepted |
| T-03-08 | Information Disclosure | parse_bdmt | low | accept | Disc title metadata is public by design | closed — accepted |
| T-03-09 | Tampering (XSS) | ChapterList.tsx | medium | mitigate | No `dangerouslySetInnerHTML`/`innerHTML` in ChapterList/ChapterEditor — all names render via JSX expressions (React auto-escape). Tests: ChapterList suite green | closed |
| T-03-10 | Tampering | ChapterEditor.tsx | medium | mitigate | `web/components/ChapterEditor.tsx:129` `maxLength={200}`; `:27` invalid time → `isNaN` guard clears to null. Tests: ChapterEditor suite green | closed |
| T-03-11 | Denial of Service | ChapterEditor.tsx | low | accept | Client-side row spam bounded by API cap (T-03-02) | closed — accepted |

*Status: open · closed · open — below high threshold (non-blocking)*
*Severity: critical > high > medium > low — only open threats at or above workflow.security_block_on (high) count toward threats_open*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| A-03-01 | T-03-03 | Chapter names are user-contributed public metadata; display path auto-escapes | plan threat register (03-01) | 2026-04-04 |
| A-03-02 | T-03-04 | Chapter data is CC0 public; no PII expected | plan threat register (03-01) | 2026-04-04 |
| A-03-03 | T-03-07 | bdmt XML on real discs is <10KB; memory risk negligible | plan threat register (03-02) | 2026-04-04 |
| A-03-04 | T-03-08 | Disc title metadata is intended for the public database | plan threat register (03-02) | 2026-04-04 |
| A-03-05 | T-03-11 | Client-side only; server enforces 999 chapters/title cap | plan threat register (03-03) | 2026-04-04 |

*Accepted risks do not resurface in future audit runs.*

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-29 | 11 | 11 | 0 | agent (secure-phase, ASVS L1) |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-11-29
