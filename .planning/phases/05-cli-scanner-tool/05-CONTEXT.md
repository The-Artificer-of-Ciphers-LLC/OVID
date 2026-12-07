# Phase 5: CLI Scanner Tool - Context

**Gathered:** 2026-11-30
**Status:** Ready for planning

<domain>
## Phase Boundary

Users can scan physical discs or ISOs from the command line and install via pip:
`ovid scan` (auto), `ovid scan --wizard`, and `ovid scan --batch` in the existing
`ovid-client` package — fingerprint → lookup → auto-submit on miss — plus
`ovid login`/`logout`/`whoami`, PyPI publication of `ovid-client` 0.3.0, GitHub
Release binaries, and platform-specific install docs (CLI-01…CLI-06).

TMDB matching depth in `--wizard` reuses the existing `_tmdb_search_flow`; set
membership and chapter prompts inherit Phase 2/3 decisions. New capabilities
(scoped tokens, disc-swap loop, Windows support, keyring) are NOT in this phase.

</domain>

<decisions>
## Implementation Decisions

### Disc Access & Mounting
- **D-01:** Hybrid mount model: an already-mounted folder path is used directly; a raw device is auto-mounted through a user-space helper (udisks2 on Linux, `diskutil` on macOS) with no sudo; on mount failure print per-platform fix instructions (e.g. missing `udftools`) and exit. Headless/container users pre-mount and pass the mount path (see D-07).
- **D-02:** `ovid scan` with no path auto-discovers the optical drive (diskutil on macOS, /sys or lsblk on Linux). Explicit paths always win: raw device, mount point, ISO file, or ripped folder.
- **D-03:** Failure UX: rich error panel naming what failed plus the per-platform fix, a stable distinct non-zero exit code per failure class (no disc, unreadable, data disc, mount refused, drive busy, pending-login), and a machine-readable `--json` error payload consistent with the existing `fingerprint --json`. — **Reversibility:** costly — once wrappers branch on exit-code numbers and JSON field names they become a published CLI contract; changing them breaks ARM/scripts.
- **D-04:** Disc stays mounted by default after success; `ovid scan --eject` unmounts and ejects on success (seeding-loop and ARM friendly).
- **D-05:** ISO files are read directly through the existing pycdlib backend — never mounted, never requires root. If a layout can't be parsed directly, report that per file; no mount fallback. Keeps `--batch` fully unattended.
- **D-06:** Multi-drive: auto-discovery picks the drive that actually has a disc; if two drives are both loaded, error; `--drive /dev/sr1` pins a specific drive.
- **D-07:** Desktop-first. Headless/container environments: docs show the manual one-command mount and users pass the mount path; no privileged mount(8) fallback in the CLI. ARM keeps its own auto-submit pipeline, independent of this CLI.
- **D-08:** macOS cannot natively mount Blu-ray UDF 2.5. Researcher MUST first evaluate mount-free BD structure reads (BDMV/AACS straight from the raw device — fingerprinting needs structures, not a mounted filesystem); if infeasible, fall back to a clear error pointing at Linux/ARM or a UDF driver. DVDs (ISO9660/UDF 1.02) mount fine on both platforms.
- **D-09:** `--wait [SECS]` polls until the disc is readable or the timeout expires; default behavior fails fast so wrappers keep full control of retry timing.
- **D-10:** Mount cleanup policy: on success, unmount what scan mounted (`--eject` also ejects); on failure, LEAVE the auto-mount in place for inspection/retry and say so in the error output.
- **D-11:** One source model: `scan` accepts folder (VIDEO_TS/BDMV), ISO, raw device, and mount point — whatever `fingerprint` already takes. `--batch` therefore accepts folders containing ISOs and/or disc folders.
- **D-12:** Best-effort busy check (lsof/fuser or device lock) before touching the drive; if busy, stable exit code + message that ARM appears to be using the drive. Skip the check silently where it isn't available.
- **D-13:** Progress: rich progress with named stages (mount → fingerprint → lookup → submit) and the resulting fingerprint on completion; degrade to plain lines when stdout is not a TTY or `--json` is set.

### Auth & Credentials
- **D-14:** Credentials persist in `~/.config/ovid/config.toml` written by `ovid login`; precedence flags (`--api-url`/`--token`) > env (`OVID_API_URL`/`OVID_TOKEN`) > config file.
- **D-15:** `ovid login` runs the existing browser OAuth flow with a localhost callback, then stores the 30-day refresh token and transparently renews access tokens. Headless fallback: paste a token into config (documented). — **Reversibility:** costly — the localhost-callback redirect URIs must be registered with each OAuth provider; swapping the flow means re-registering every provider app.
- **D-16:** Unauthenticated `scan` is a best-effort partial run: fingerprint + lookup always run; on a miss with no credentials, stop before submit, print the full would-be-submission structure, exit with the dedicated pending-login code and a "run ovid login" hint; `--json` includes the pending submission so it can be saved and replayed.
- **D-17:** Config file is plain text written with 0600 owner-only permissions (gh/aws/pip convention). OS keyring is a deferred idea.
- **D-18:** `ovid login` defaults to GitHub; `--provider google|apple|mastodon|indieauth` selects another; interactive picker offered on first run if GitHub isn't wanted.
- **D-19:** With nothing configured, the CLI talks to canonical `https://oviddb.org`; config/env/flag redirect for self-hosters and dev.
- **D-20:** `ovid logout` deletes local tokens AND calls server-side revocation when reachable; offline it still wipes locally and notes the token may remain valid server-side. (Planner: verify a revocation endpoint exists; if not, budget the minimal API addition or degrade to local-only with a note.)
- **D-21:** New `ovid whoami` command: shows logged-in identity, provider, api_url, and token freshness.
- **D-22:** Config format is TOML. With the Python ≥3.11 floor (D-44) use stdlib `tomllib` read-only — no backport dependency.
- **D-23:** Windows: best-effort, not supported. Code must import cleanly on Windows, but discovery/mount/eject are macOS+Linux only; docs state "unsupported this release"; no install docs, CI, or bug promises.
- **D-24:** Ship today's full-authority tokens for the CLI (same trust as a web session, on a user-owned 0600 file). Scoped CLI tokens deferred to a future phase.
- **D-25:** Expiry UX: one-line proactive warning when the stored refresh token is <7 days from expiry. Researcher MUST verify whether the API rotates/extends refresh tokens on use (sliding) — if it slides, the 30-day wall mostly disappears.
- **D-26:** `ovid login` auto-opens the browser (webbrowser.open) and ALWAYS prints the URL + callback port underneath (SSH-friendly).
- **D-27:** Config stores credentials keyed by server URL (`[servers."https://oviddb.org"]` tables): switching `--api-url` swaps to that server's token; prevents cross-host token leakage. — **Reversibility:** costly — the config file is user-edited; schema changes after launch need migration or dual-read.
- **D-28:** Concurrent CLI processes: brief file lock around refresh+write, reload config before refreshing. Researcher verifies the API's refresh rotation/reuse semantics so the lock matches reality.

### Auto-Submit & Batch Behavior
- **D-29:** Auto mode submits the full normalized structure (titles/tracks/chapters per Phase 3 extraction) plus the extracted bdmt disc title as raw metadata — NEVER a guessed TMDB movie link. Entry lands `unverified`; identity is attached by humans or `--wizard`. — **Reversibility:** costly — submitted entries are immutable community data; a wrong auto-TMDB policy at 500-disc seeding scale would pollute the database.
- **D-30:** Auto mode submits silently, then prints what was submitted plus the entry URL; `--dry-run` performs everything except the POST and prints the payload.
- **D-31:** `--batch` dedupes within the run: the first file producing a given fingerprint is processed; later identical files report "duplicate of <file>" and are skipped.
- **D-32:** Batch fault policy: always finish the run. Per-file status line (known / miss-submitted / duplicate / failed+reason), final summary with counts, exit 0 when clean and a distinct code when any file failed. Re-runs are cheap because known fingerprints skip fast — no resume state file.
- **D-33:** HTTP 429 handling: honor `Retry-After` (capped ~5 min), retry with exponential backoff up to N attempts, then count that file failed and continue the batch.
- **D-34:** Batch is strictly sequential — predictable logs, gentle on the single-server Redis rate limiter, trivially correct.
- **D-35:** `--batch` takes a folder, recursive by default (ISOs + VIDEO_TS/BDMV folders), silently ignoring obviously-unscannable files; `--no-recursive` for top level only.
- **D-36:** Result UX: known disc → rich entry card (title/edition/disc-number/confidence + oviddb.org URL — answers ARM's "what is this disc?"). After auto-submit → "marked unverified — add movie identity: `ovid scan --wizard`" one-liner with the entry URL.
- **D-37:** Success contract: exit 0 for ALL successes (known / submitted / pending-login); the state travels in `--json` fields. Failure classes keep distinct non-zero codes (D-03).

### Packaging & Distribution
- **D-38:** Distribution = PyPI `ovid-client` (wheel + sdist) as THE install, PLUS standalone binaries attached to GitHub Releases (per PROJECT.md's Mac/Linux binary-distribution line).
- **D-39:** macOS Gatekeeper: CI signs + notarizes when Developer ID credentials are configured; otherwise ships unsigned with a copy-paste `xattr -d com.apple.quarantine` line in the release notes. Works either way; no launch blocker.
- **D-40:** First public release is version 0.3.0, tracking the milestone (0.1.0 → 0.2.0 → 0.3.0).
- **D-41:** Release plumbing: pushing tag `ovid-client-v0.3.0` triggers a CI workflow that builds wheel/sdist, publishes to PyPI via OIDC trusted publishing (no stored token), and builds + attaches PyInstaller binaries to the GitHub Release. One tag, everything ships. — **Reversibility:** costly — PyPI project settings (trusted publishing config, name reservation) are external state; redoing the pipeline after public adoption is user-visible.
- **D-42:** Binary shapes: plain `.tar.gz` with the `ovid` binary inside for macOS universal2, Linux x86_64, and Linux aarch64 (Raspberry Pi — the common home-media box).
- **D-43:** One distribution: `ovid-client` ships library + `ovid` CLI together; no `ovid`-only package split.
- **D-44:** Raise `requires-python` to `>=3.11` for the public release (drops the EOL-3.9 tail; stdlib tomllib everywhere per D-22). — **Reversibility:** costly — published wheels advertise the floor; lowering it later means rebuilding/test matrices but is technically open.
- **D-45:** Install docs (CLI-06): `ovid-client/README.md` carries the 30-second version (rendered on PyPI); `docs/installation.md` on the mkdocs site carries the full per-distro matrix (macOS Homebrew; Ubuntu/Debian apt; Fedora dnf; + headless manual-mount notes from D-07).

### Claude's Discretion
- Exit-code numeric assignments (keep classes distinct and documented) and JSON field naming beyond the states named in D-16/D-37
- Auto-mount point locations and helper command details; eject implementation
- Backoff constants, `--wait` poll interval, expiry-warning lead time tuning
- rich styling/layout details; plain-line fallback formatting
- File-lock mechanism (fcntl vs portalocker), lock timeout values
- PyInstaller spec, CI matrix layout, artifact naming; signing step wiring once creds exist
- Test fixture design (fake devices, stub udisks/diskutil, ISO fixtures), reusing existing `test_cli_submit`/`test_cli_lookup` patterns
- Config TOML table naming and migration handling for first-run creation

### Research Questions (for gsd-phase-researcher)
- R-01: Mount-free Blu-ray reads on macOS — can BDMV/AACS structures be read from the raw device without mounting UDF 2.5 (pycdlib device access / direct block reads)? Decides D-08's primary vs fallback branch.
- R-02: Refresh-token semantics — does the API rotate/extend refresh tokens on use? Decides D-25/D-28 behavior.
- R-03: Does a token-revocation endpoint exist for `ovid logout` (D-20)?
- R-04: Is the `ovid-client` name available/claimable on PyPI? (name-squat check before CLI-05 work)
- R-05: udisks2/diskutil invocation specifics and Linux group requirements (cdrom/plugdev) for user-space mount + eject + raw-device read.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Scope & requirements
- `.planning/ROADMAP.md` §Phase 5 — goal, depends-on (Phase 1), success criteria 1–5
- `.planning/REQUIREMENTS.md` §CLI-01…CLI-06 — the six locked requirements
- `.planning/PROJECT.md` §Constraints — C-library policy, API auth contract, Gitflow/conventional commits

### Prior-phase decisions this phase inherits
- `.planning/phases/02-multi-disc-set-support/02-CONTEXT.md` — D-11 (edition-name autocomplete list), D-12 (wizard set-membership prompt "This looks like disc N. Part of a set? [Y/n]"), D-14 (additive-only API changes)
- `.planning/phases/03-chapter-name-data/03-CONTEXT.md` — D-01…D-09 (chapters extracted during fingerprinting; missing bdmt is silent skip; region-matched bdmt selection; name-less DVD chapters)

### Existing CLI & client
- `ovid-client/src/ovid/cli.py` — existing click group (`fingerprint`, `lookup`, `submit`), `_detect_and_fingerprint`, `_open_disc`, `_is_bd_path`, `_tmdb_search_flow`, rich rendering conventions
- `ovid-client/pyproject.toml` — package metadata, deps, console entry point to extend
- `docs/cli-reference.md` — existing CLI docs to extend with scan/login/logout/whoami

### Disc reading & platform behavior
- `docs/fingerprint-spec.md` — fingerprint algorithms the scanner relies on (OVID-DVD-1, BD Tier 1/2)
- `docs/arm-integration.md` — ARM pipeline context (busy-drive framing, register endpoint, why CLI ≠ ARM path)
- `docs/adr/0001-stage-libdvdread-disc-identity-migration.md` — dvdread adapter decisions affecting DVD reads
- `CONTEXT.md` (repo root) — glossary: Normalized Disc Structure / Title / Track

### Platform docs targets
- `docs/self-hosting.md` — headless manual-mount conventions to mirror in CLI docs (D-07)
- `mkdocs.yml` — site nav where `docs/installation.md` (D-45) must be registered

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `ovid-client/src/ovid/cli.py` — click group + `--api-url`/`--token` option pattern + `--json` on fingerprint; `scan`, `login`, `logout`, `whoami` join this group
- `_detect_and_fingerprint()` / `_open_disc()` / `_is_bd_path()` — source-type detection reused by scan (D-11)
- `disc.py`, `bd_disc.py`, `dvdread_adapter.py`, folder/ISO/drive reader backends — the four scan source types already exist at library level
- `bdmt_parser.py`, `mpls_parser.py` — CLI-04 extraction (Phase 3 wired them into fingerprinting)
- `submission.py`, `client.py` — POST/GET API client for lookup + submit; `tmdb.py` + `_tmdb_search_flow` for the wizard
- `tests/test_cli_submit.py` / `test_cli_lookup.py` — CliRunner test patterns to extend

### Established Patterns
- click commands with rich output, `--json` machine mode, plain fallback on non-TTY
- Write endpoints need Bearer tokens; reads are public (PROJECT.md API contract)
- Conventional commits + Gitflow; pytest for the client package

### Integration Points
- `POST /v1/disc` (auto-submit incl. set membership + chapters), `GET /v1/disc/{fingerprint}`, `GET /v1/set` search (wizard), OAuth provider apps (localhost callback registration), slowapi/Redis rate limits (Phase 1) on batch traffic
- `docs/cli-reference.md` + `mkdocs.yml` nav + `ovid-client/README.md` (PyPI long_description)

</code_context>

<specifics>
## Specific Ideas

- Launch success criterion verbatim: `pip install ovid-client && ovid scan /dev/sr0` must work end-to-end — the zero-config cold-start is the product moment (D-19 default URL, D-02 discovery, D-16 partial run).
- Operational context: founder seeds ≥500 discs from a physical shelf with this tool — `--eject` + `--wait` + `--batch` are the seeding primitives; keep per-file output scannable at that scale.
- ARM friendliness is a recurring theme: busy-drive message wording, machine JSON, entry-card answer to "what is this disc?".

</specifics>

<deferred>
## Deferred Ideas

- OS keyring (macOS Keychain / Secret Service) for token storage — future alternative to the 0600 config file (D-17)
- Scoped CLI tokens (submit-only authority) — needs API auth work; future phase (D-24)
- Interactive disc-swapping loop (`--loop`/`--watch`) — shell loop over `ovid scan --eject` with `--wait` covers launch seeding (D-04/D-09)
- Windows support as a third platform — explicitly out this release (D-23)
- Standalone-binary breadth beyond tar.gz (dmg/deb/rpm/AppImage) — revisit post-launch (D-42)

</deferred>

---

## Owner Resolutions (plan-phase, 2026-11-30)

Owner decisions resolving RESEARCH.md open questions — locked, planner must honor:

- **R-D1 (D-16 vs D-37):** D-37 wins. Pending-login exits **0**; non-zero exit codes stay strictly for failures. Update the exit-code table accordingly.
- **R-D2 (login callback):** The production API's loopback-redirect `CORS_ORIGINS` allowlist change **lands in this phase** as its one required API change. Paste-a-token remains the documented fallback path.
- **R-D3 (D-42 macOS binary):** GitHub Release ships a **universal2** macOS binary (Apple Silicon + Intel).
- **R-D4 (release channel):** The 0.3.0 GitHub Release is a **full release** — drop `--prerelease` from the release flow for 0.3.0.
- **R-D5 (macOS BD mount):** No hardware experiment gate. Plan the **no-mount fallback path as primary-on-macOS** for Blu-ray UDF 2.5; verify real-hardware behavior during execution/UAT.

---

*Phase: 5-CLI Scanner Tool*
*Context gathered: 2026-11-30*
