# Phase 5: CLI Scanner Tool — Research

**Researched:** 2026-11-30
**Domain:** Python CLI distribution (pip/PyPI + PyInstaller binaries), disc mounting/fingerprinting on macOS/Linux, OAuth device login from a terminal
**Confidence:** HIGH for in-repo facts (all cited file:line read this session) and for the PyPI/release-plumbing state (registry + GitHub API queried this session); MEDIUM for OS-level mount behavior (authoritative man pages + upstream issue threads, one conflict flagged); LOW where tagged `[ASSUMED]`.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

#### Disc Access & Mounting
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

#### Auth & Credentials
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

#### Auto-Submit & Batch Behavior
- **D-29:** Auto mode submits the full normalized structure (titles/tracks/chapters per Phase 3 extraction) plus the extracted bdmt disc title as raw metadata — NEVER a guessed TMDB movie link. Entry lands `unverified`; identity is attached by humans or `--wizard`. — **Reversibility:** costly — submitted entries are immutable community data; a wrong auto-TMDB policy at 500-disc seeding scale would pollute the database.
- **D-30:** Auto mode submits silently, then prints what was submitted plus the entry URL; `--dry-run` performs everything except the POST and prints the payload.
- **D-31:** `--batch` dedupes within the run: the first file producing a given fingerprint is processed; later identical files report "duplicate of <file>" and are skipped.
- **D-32:** Batch fault policy: always finish the run. Per-file status line (known / miss-submitted / duplicate / failed+reason), final summary with counts, exit 0 when clean and a distinct code when any file failed. Re-runs are cheap because known fingerprints skip fast — no resume state file.
- **D-33:** HTTP 429 handling: honor `Retry-After` (capped ~5 min), retry with exponential backoff up to N attempts, then count that file failed and continue the batch.
- **D-34:** Batch is strictly sequential — predictable logs, gentle on the single-server Redis rate limiter, trivially correct.
- **D-35:** `--batch` takes a folder, recursive by default (ISOs + VIDEO_TS/BDMV folders), silently ignoring obviously-unscannable files; `--no-recursive` for top level only.
- **D-36:** Result UX: known disc → rich entry card (title/edition/disc-number/confidence + oviddb.org URL — answers ARM's "what is this disc?"). After auto-submit → "marked unverified — add movie identity: `ovid scan --wizard`" one-liner with the entry URL.
- **D-37:** Success contract: exit 0 for ALL successes (known / submitted / pending-login); the state travels in `--json` fields. Failure classes keep distinct non-zero codes (D-03).

#### Packaging & Distribution
- **D-38:** Distribution = PyPI `ovid-client` (wheel + sdist) as THE install, PLUS standalone binaries attached to GitHub Releases (per PROJECT.md's Mac/Linux binary-distribution line).
- **D-39:** macOS Gatekeeper: CI signs + notarizes when Developer ID credentials are configured; otherwise ships unsigned with a copy-paste `xattr -d com.apple.quarantine` line in the release notes. Works either way; no launch blocker.
- **D-40:** First public release is version 0.3.0, tracking the milestone (0.1.0 → 0.2.0 → 0.3.0).
- **D-41:** Release plumbing: pushing tag `ovid-client-v0.3.0` triggers a CI workflow that builds wheel/sdist, publishes to PyPI via OIDC trusted publishing (no stored token), and builds + attaches PyInstaller binaries to the GitHub Release. One tag, everything ships. — **Reversibility:** costly — PyPI project settings (trusted publishing config, name reservation) are external state; redoing the pipeline after public adoption is user-visible.
- **D-42:** Binary shapes: plain `.tar.gz` with the `ovid` binary inside for macOS universal2, Linux x86_64, and Linux aarch64 (Raspberry Pi — the common home-media box).
- **D-43:** One distribution: `ovid-client` ships library + `ovid` CLI together; no `ovid`-only package split.
- **D-44:** Raise `requires-python` to `>=3.11` for the public release (drops the EOL-3.9 tail; stdlib tomllib everywhere per D-22). — **Reversibility:** costly — published wheels advertise the floor; lowering it later means rebuilding/test matrices but is technically open.
- **D-45:** Install docs (CLI-06): `ovid-client/README.md` carries the 30-second version (rendered on PyPI); `docs/installation.md` on the mkdocs site carries the full per-distro matrix (macOS Homebrew; Ubuntu/Debian apt; Fedora dnf; + headless manual-mount notes from D-07).

### the agent's Discretion
- Exit-code numeric assignments (keep classes distinct and documented) and JSON field naming beyond the states named in D-16/D-37
- Auto-mount point locations and helper command details; eject implementation
- Backoff constants, `--wait` poll interval, expiry-warning lead time tuning
- rich styling/layout details; plain-line fallback formatting
- File-lock mechanism (fcntl vs portalocker), lock timeout values
- PyInstaller spec, CI matrix layout, artifact naming; signing step wiring once creds exist
- Test fixture design (fake devices, stub udisks/diskutil, ISO fixtures), reusing existing `test_cli_submit`/`test_cli_lookup` patterns
- Config TOML table naming and migration handling for first-run creation

### Deferred Ideas (OUT OF SCOPE)
- OS keyring (macOS Keychain / Secret Service) for token storage — future alternative to the 0600 config file (D-17)
- Scoped CLI tokens (submit-only authority) — needs API auth work; future phase (D-24)
- Interactive disc-swapping loop (`--loop`/`--watch`) — shell loop over `ovid scan --eject` with `--wait` covers launch seeding (D-04/D-09)
- Windows support as a third platform — explicitly out this release (D-23)
- Standalone-binary breadth beyond tar.gz (dmg/deb/rpm/AppImage) — revisit post-launch (D-42)
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description (from REQUIREMENTS.md) | Research Support |
|----|-------------|------------------|
| CLI-01 | `ovid scan /dev/sr0` (or mount path) — auto mode: mount, fingerprint, check OVID, auto-submit structure if miss | §Answers R-01/R-05 (mount model + what pycdlib can/can't read raw), Pattern 1 (source detection reuse), Pattern 2 (mount helper seam), existing `_detect_and_fingerprint`/`_open_disc` [VERIFIED: ovid-client/src/ovid/cli.py:287-313] |
| CLI-02 | `ovid scan --wizard /dev/sr0` — guided mode: prompt for TMDB match, edition name, disc number before submit | Existing `_tmdb_search_flow` [VERIFIED: cli.py:327-389] and the full `submit` wizard step sequence [VERIFIED: cli.py:69-262] |
| CLI-03 | `ovid scan --batch /path/to/isos` — batch mode: scan folder of ISOs, submit all misses in one run | D-31…D-35 semantics; §Pitfall 3 (BD ISOs are NOT readable by the existing pycdlib backend — per-file failure per D-05); ISO fixture generation for tests |
| CLI-04 | Auto mode extracts bdmt_*.xml disc title and MPLS chapter timestamps when available | Already built at library level in Phase 3: `bdmt_parser.py`, `mpls_parser.py`, and `build_submit_payload` carries `disc_label`/`region_code` [VERIFIED: ovid-client/src/ovid/submission.py:58-63]; scan auto mode inherits this by reusing the same normalize→payload path |
| CLI-05 | `ovid-client` published to PyPI under the name `ovid-client` | Name already OWNED by this project — 0.2.0 on PyPI since 2026-04-04 [VERIFIED: pypi.org/pypi/ovid-client/json]; trusted publishing already working via `release.yml` (see §Release Plumbing); remaining work = version bump, `requires-python` bump, tag pattern, tar.gz packaging |
| CLI-06 | Platform-specific install docs for macOS (Homebrew deps) and Linux (apt/dnf deps) | `docs/installation.md` does NOT exist yet (Wave 0 file); mkdocs nav must register it [VERIFIED: mkdocs.yml:33-49]; CI `docs-build` runs `mkdocs build --strict` [VERIFIED: .github/workflows/ci.yml:124-133] |
</phase_requirements>

## Summary

Phase 5 is much smaller than it looks. The scan pipeline it promises — detect source → fingerprint → normalize (incl. bdmt title + MPLS chapters) → lookup → build submit payload → POST — **already exists end-to-end as library + CLI primitives**: `_open_disc`/`_detect_and_fingerprint` (source detection), `normalize_disc_structure` + `build_submit_payload` (payload incl. `disc_label`/`region_code`), `OVIDClient.lookup`/`submit` (HTTP), and the full interactive wizard inside `ovid submit` (TMDB → edition → disc# → set membership). The new work is a **composition layer** (`ovid scan` auto/wizard/batch), a **credentials layer** (`~/.config/ovid/config.toml`, `login`/`logout`/`whoami`), a **mount/discovery layer** (udisks2/diskutil subprocess helpers), and **release plumbing** (tag-triggered PyPI + tar.gz binaries + install docs).

Three research answers change the plan's shape. **(1)** The API has **no refresh tokens and no revocation endpoint** — it issues a single 30-day HS256 JWT [VERIFIED: api/app/auth/jwt.py, `create_access_token` payload `{"sub","exp":now+30d,"iss"}`; grep for `revoke|logout` across `api/app/` returns nothing]. D-15's "store the 30-day refresh token and transparently renew" and D-25/D-28's rotation questions therefore have no server counterpart: the CLI stores the 30-day JWT itself, reads its `exp` claim client-side (decodable without the secret) for the D-25 <7-day warning, and re-runs login on expiry. D-20's server-side revocation should **degrade to local-only** — stateless-JWT revocation needs a denylist in the hot auth path, disproportionate here, and D-20 explicitly permits the degrade. **(2)** The existing pycdlib backend **cannot read Blu-ray volumes at all** — pycdlib only understands UDF-*bridge* images and is structurally blocked on the ISO9660 PVD that pure-UDF BD volumes lack (upstream issue #19, open since 2019) [CITED: github.com/clalancette/pycdlib/issues/19]. So D-08's mount-free-BD branch is **infeasible with current deps**: BD (ISO or raw device) needs a mounted filesystem (Linux kernel UDF ≥2.50 read since 2.6.26 [CITED: man7.org/linux/man-pages/man8/mkudffs.8.html compatibility table]) or a future C-library dependency; per D-05/D-08 the CLI reports BD-ISO unparseability per file and points macOS BD users at Linux/ARM. **(3)** The `ovid-client` PyPI name is **already owned by this project** (0.2.0 published 2026-04-04 via `release.yml`, which succeeded and matches the upload timestamp [VERIFIED: pypi.org/pypi/ovid-client/json + GitHub Actions run list]) — the squatting risk STATE.md flagged is closed, and OIDC trusted publishing is already configured **against the filename `release.yml`**, which constrains how D-41's `ovid-client-v*` tag trigger may be implemented.

**Primary recommendation:** Ship `ovid scan`/`login`/`logout`/`whoami` as thin compositions over the existing client library, keep ALL OS interaction behind one injectable mount-helper module (subprocess list-args, never shell), extend the existing `release.yml` (do not create a new workflow file — PyPI trusted publishing is filename-bound), and treat the loopback-redirect allowlist in `api/app/auth/routes.py` as the phase's only required API change.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Source detection (folder/ISO/device/mount) | Client (ovid-client lib) | — | Already lives in `ovid.readers.open_reader` + `cli._open_disc`; scan reuses, never re-implements |
| Disc mount / unmount / eject / drive discovery | Client OS-adapter layer (new `ovid/mount.py`) | OS (`udisks2`/`diskutil` own privileged work) | D-01: CLI never mounts itself; it drives user-space helpers and interprets their exit codes |
| Fingerprint → normalize → submit payload | Client (existing lib) | — | `normalize_disc_structure`/`build_submit_payload` are format-agnostic and already carry CLI-04 data |
| Identity resolution (primary + aliases) | API | Client computes candidates | Per ARCHITECTURE research: server stays format-ignorant; scan must submit via the same `DiscIdentitySet` path `submit` uses |
| Disc lookup / submit / set search | API | Client HTTP wrapper | Existing `OVIDClient`; write endpoints need Bearer (PROJECT.md API contract) |
| OAuth provider dance (GitHub/Google/…) | API | Browser (user's) | Providers are registered to the **API's** callback URL; the CLI only receives the finished OVID JWT back (see R-02 note — cheaper than D-15 assumed) |
| Token storage + expiry UX | Client (`~/.config/ovid/config.toml`, 0600) | — | D-14/D-17/D-27: local file is the client's private state |
| Packaging / PyPI publish / GH-release binaries | CI (GitHub Actions) | PyPI (external state) | Release-time only; no runtime tier |
| Install docs (per-distro deps) | Docs site (mkdocs) + PyPI README | — | D-45 two-tier docs |

## Answers to CONTEXT.md Research Questions

### R-01 — Mount-free Blu-ray reads: **INFEASIBLE with the current stack; take D-08's fallback branch**

- pycdlib (the existing backend) opens only images/devices that contain an ISO9660 Primary Volume Descriptor; BD-ROM/BD ISOs are **pure UDF 2.50 with no PVD**. The maintainer states pycdlib "only understands the UDF 'Bridge' format" and that a "deep-seated reliance on the existence of a Primary Volume Descriptor" has blocked pure-UDF support since 2019 (issue still Open) [CITED: github.com/clalancette/pycdlib/issues/19]. This applies identically to an ISO file or a raw block device — the failure is at `PyCdlib.open()` parsing, before any file access. **`DriveReader`'s raw-device path (block device → `ISOReader`) therefore only works for DVDs** [VERIFIED: ovid-client/src/ovid/readers/drive.py:43-57].
- Consequence for the CLI: BD scanning requires a **mounted** filesystem view (so `BDFolderReader` can read `BDMV/PLAYLIST/*.mpls`, `BDMV/META/disc/bdmt_*.xml`). Linux gets this sudo-free (kernel reads UDF 2.50 since 2.6.26 [CITED: mkudffs(8) man page table]; udisks2 mounts it in user space). macOS: see Open Question 1 — plan for the D-08 fallback error.
- Real mount-free alternatives exist but are C-library dependencies the pure-Python client has deliberately avoided: `libudfread`/`libbluray` (VideoLAN) parse UDF themselves from a device/file. Adding one now contradicts the client's current dep set (`pycdlib, click, requests, rich, tmdbv3api` [VERIFIED: ovid-client/pyproject.toml:30-36]) and PROJECT.md's "C libraries installed separately by users" constraint; a brand-new pure-Python project, `OxideAV/oxideav-bluray` (created 2026-05-17, 2 stars, active [VERIFIED: GitHub API]), is too immature to depend on. **Do not adopt either this phase.** Note for later: STACK.md's `bluread` recommendation would have unlocked this, but the shipped BD path (Phase 3) went pure-Python with `mpls_parser.py` instead — that choice is what R-01 is now confirming.

### R-02 — Refresh-token semantics: **there are no refresh tokens; the 30-day JWT is the whole credential**

- `api/app/auth/jwt.py` `create_access_token(user_id)` → `{"sub","exp": now + JWT_EXPIRY_DAYS days (default 30, env `OVID_JWT_EXPIRY_DAYS`),"iat","iss":"ovid"}`, HS256 [VERIFIED: api/app/auth/jwt.py; api/app/auth/config.py:44]. `get_current_user` accepts only `Authorization: Bearer <that JWT>` and maps expiry to `401 {"error":"expired_token"}` [VERIFIED: api/app/auth/deps.py:18-59]. Grepping `api/app/` for refresh semantics finds only `db.refresh()` ORM calls — **no refresh-token issuance, rotation, or storage anywhere.**
- PROJECT.md's constraint line "JWT (1-hour access, 30-day refresh)" is **stale vs. the code** — there is no 1-hour access token either.
- Therefore: D-25's expiry warning is implemented by decoding the stored JWT's `exp` claim client-side (base64 payload, no signature verification needed for display — never treat client-side decode as validation). D-28's file lock is still worth having (two `ovid` processes rewriting the same config), but there is no refresh-write race against the server. "Renews access tokens" (D-15) degrades to: on `401 expired_token`, print "run ovid login again". If the owner wants true sliding sessions later, that is an API phase (refresh-token issuance), not a CLI fix.

### R-03 — Token-revocation endpoint: **does not exist — degrade `logout` to local-only per D-20's own escape hatch**

- No `logout`/`revoke` route exists in `api/app/` (grep clean). Revoking a stateless HS256 JWT server-side requires a denylist/jti table consulted in `get_current_user` — a hot-path API change with a cache-invalidation story, disproportionate to `logout` UX and out of this phase's client scope. **Recommendation:** `ovid logout` deletes the server's entry from config.toml and prints "the token remains valid until its 30-day expiry; revoke via your account if that matters" — D-20's documented offline behavior, made the permanent behavior; flag a server-side revocation endpoint as a v0.4 candidate.
- `whoami` data source exists: `GET /v1/auth/me` → `{id, username, email, display_name, role, email_verified}` [VERIFIED: api/app/auth/routes.py:318-329]; provider + api_url + `exp` come from local config.

### R-04 — PyPI name: **already claimed by this project — no reservation task needed**

- `https://pypi.org/pypi/ovid-client/json` → 200, version `0.2.0`, author "OVID Contributors", project URLs point at this repo; wheel+sdist uploaded 2026-04-04T03:32Z [VERIFIED: PyPI JSON API, queried this session]. STATE.md's "[Research]: PyPI name not yet registered" blocker is **stale — close it.** Phase 5 publishes 0.3.0 to the existing project.
- The v0.2.0 GitHub Actions release run (tag push, commit "bump ovid-client to 0.2.0, remove PyPI environment name, decouple release from PyPI") completed **success** at 2026-04-04T03:25Z, 7 minutes before the PyPI upload timestamp [VERIFIED: GitHub API workflow-runs list] → the `pypi` job in `release.yml` (OIDC `id-token: write` + `pypa/gh-action-pypi-publish@release/v1` [VERIFIED: .github/workflows/release.yml:43-67]) published through **working trusted publishing**. External state to keep: PyPI's trusted-publisher config binds **repository + workflow filename** — see Release Plumbing below.

### R-05 — udisks2/diskutil invocation + group requirements

**Linux (sudo-free via udisks2/polkit):**
- Mount: `udisksctl mount --block-device /dev/sr0` → prints `Mounted /dev/sr0 at /run/media/$USER/<label>.`; unmount: `udisksctl unmount --block-device /dev/sr0`; tray-open: `udisksctl power-off --block-device /dev/sr0` (safer than eject for ARM loops) [CITED: freedesktop udisks `udisksctl(1)` man page]. All three are polkit-agent (desktop session) operations — no sudo, no cdrom-group requirement **for mounting**.
- Raw-device *reads* (what D-08 would need, and what `--batch` never does): `/dev/sr0` is typically `root:cdrom 0660` on Debian/Ubuntu — raw reads need the `cdrom` group; that's exactly why the mount-first model (D-01) is right for desktop users and why the docs should tell headless/Pi users to add themselves to `cdrom` only if they insist on raw paths. `[ASSUMED]` (distro-dependent mode bits; verify wording in install docs against Ubuntu/Fedora images).
- Drive discovery: `lsblk -rno NAME,TYPE,RO,RM,SIZE,MOUNTPOINTS /dev/sr*` or read `/sys/class/block/sr*/` (`device/model`, and `udisksctl info -b /dev/sr0 -p IdOpticalDisc` for "disc inserted") [ASSUMED — property names must be verified on a real Linux box during implementation; the CLI should degrade to "pass a path" when discovery returns nothing].
- `udftools` is **not** needed to read/mount BD UDF (kernel driver does UDF 2.50 read since 2.6.26 [CITED: mkudffs(8)]); the D-01 "missing udftools" fix-instruction example should instead name the real failure: no udisks2 (minimal/container systems) → "mount manually: `sudo mount -t udf /dev/sr0 /mnt` then pass the path" (mirrors D-07's manual-mount doc convention).

**macOS:**
- Mount/unmount/eject via `diskutil mount <disk>`, `diskutil unmount <disk>`, `diskutil unmountDisk <disk>`, `diskutil eject <disk>` (and `drutil eject` for the tray) [CITED: man diskutil(8) / man drutil(1)]. Drive+disc discovery: `diskutil list -plist` / `diskutil info -plist <disk>` and key on `Ejectable`+`MediaName`/`VolumeName` presence [ASSUMED — exact plist keys to verify on owner's Mac].
- Raw-device reads on macOS: the existing `DriveReader` docstring already records that `/dev/diskN` wants the volume unmounted first (`diskutil unmountDisk`) [VERIFIED: readers/drive.py:22-24]; `/dev/*` block nodes are group `operator`, so raw reads without sudo are not a dependable path on stock macOS [ASSUMED]. **Design consequence: on macOS, scan of a physical disc must go through the mounted-volume path (FolderReader), not the raw path** — raw works only for DVD-and-even-then-unreliably; keep it as an advanced path and point the error text at mounting.
- DVD mount on macOS works (UDF 1.02 bridge / ISO9660) [CITED: mkudffs(8) table, read support 1.02 since Mac OS 8.1]; BD-UHD mount is the contested case (Open Question 1).

## Release Plumbing (CLI-05/CLI-06 mechanics)

Current state, read this session:

| Fact | Evidence |
|------|----------|
| `release.yml` triggers on tag `v*` only | [VERIFIED: .github/workflows/release.yml:3-6] — `ovid-client-v0.3.0` would NOT match pattern `v*` |
| Same workflow publishes PyPI via OIDC (no stored token) | [VERIFIED: release.yml:43-67: `id-token: write`, `pypa/gh-action-pypi-publish@release/v1`, `packages-dir: ovid-client/dist/`] |
| Same workflow already builds PyInstaller binaries for linux-amd64 / linux-arm64 / macos-arm64, attaches **raw binaries** to a `--prerelease` GitHub Release with SHA256SUMS | [VERIFIED: release.yml:145-258] |
| PyPI trusted publishing is configured for **this repo + file `release.yml`** (v0.2.0 proven live) | [VERIFIED via R-04 workflow-run + upload timestamps] |
| Package metadata: version `0.2.0`, `requires-python = ">=3.9"`, classifiers list 3.9–3.12, entry point `ovid = "ovid.cli:main"` | [VERIFIED: ovid-client/pyproject.toml:6-49] |
| PyInstaller hidden-import list omits Phase-2/3 modules (`ovid.submission`, `ovid.disc_structure`, `ovid.disc_identity`, `ovid.bdmt_parser`, `ovid.bd2_spec`, `ovid.dvdread_adapter`) | [VERIFIED: release.yml:180-200 vs. `src/ovid/` contents] — low risk (they're imported at module top level by `cli.py`), but the smoke test `fingerprint --help` wouldn't catch a breakage in the new `scan`/`login` import graph |

**Recommendation (honors D-41 + PyPI filename binding):** extend `release.yml` rather than creating a new workflow file: add `ovid-client-v*` to `on.push.tags`, gate the docker/web/release jobs on `github.ref_name` starting with `v` (repo releases) and run a client-only path (test → pypi → binaries → GH Release) for `ovid-client-v*`. If the planner prefers a separate `release-client.yml`, the owner must first add that filename to the PyPI project's trusted-publishers (external state, D-41's costly-reversibility item — put it in the plan as an explicit owner task, not an implementation detail). Version bump checklist: `pyproject.toml` version → `0.3.0`, `requires-python = ">=3.11"`, drop 3.9/3.10 classifiers (D-44), add 3.13/3.14? (CI pins 3.12; keep matrix as-is, classifiers must not claim untested versions), CHANGELOG entry, then tag.

D-42 gaps vs. today's CI: binaries are raw, not `.tar.gz` (wrap: `tar czf ovid-<os>-<arch>.tar.gz ovid`); `macos universal2` needs a universal2 CPython on the runner — setup-python gives arm64-only on macos-latest, so universal2 requires python-build-standalone or `--target universal2` tricks [ASSUMED approach]; current CI ships `ovid-macos-arm64` only. **Recommend** planning arm64-only macOS first (matches existing matrix; Intel Mac users `pip install`) and treating universal2 as an owner decision (Open Question 2). D-39 signing gate: `xcrun` available locally ✓, but CI signing is credential-gated — keep the unsigned + `xattr -d com.apple.quarantine` release-notes line as the default path.

## Standard Stack

### Core (no new runtime dependencies — reuse what ships)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `click` (existing dep) | >=8.0 (installed 8.3.1) | `scan`/`login`/`logout`/`whoami` join the existing `main` group | Already the CLI framework; `CliRunner` tests established [VERIFIED: pyproject.toml:30-36; tests/test_cli_lookup.py] |
| `rich` (existing dep) | >=13.0 | Progress stages (D-13), error panels (D-03), entry cards (D-36) | Already used by `submit`/`_render_lookup` |
| `pycdlib` (existing dep) | >=1.14 (PyPI latest 1.22.0, 2026-10-09) | ISO + raw-device DVD reads (D-05); also the **test-fixture generator** for synthetic DVD ISOs | Bridge-format only — see R-01; do not raise expectations above what it parses |
| `tomllib` (stdlib, 3.11+) | — | Read `config.toml` | D-22; `requires-python>=3.11` (D-44) makes the backport unnecessary |
| stdlib `http.server` + `webbrowser` + `secrets` | — | `ovid login` localhost callback listener, browser launch, CSRF `state` param | D-15/D-26 with zero new deps (gh does the same shape) |
| stdlib `subprocess` (list args) | — | `udisksctl`/`diskutil`/`drutil`/`lsblk`/`lsof`/`fuser` helpers | D-01/D-12; list-args only, never `shell=True` |
| stdlib `fcntl.flock` | — | Config write lock (D-28) | macOS+Linux only per D-23 — fcntl is sufficient; no `portalocker` needed |

### Supporting (build/release only)

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `build` | installed ✓ (`python -m build`) | wheel+sdist in CI | Already the CI build tool [VERIFIED: release.yml:58-62] |
| `pyinstaller` | 6.22.3 (PyPI, 2026-09-12) [VERIFIED: PyPI JSON] | standalone binaries for GitHub Release | Already in release.yml CI |
| `tomli-w` 1.2.0 **or hand-rolled writer** | 1.2.0 (PyPI, 2025-01-15, requires >=3.9) [VERIFIED: PyPI JSON] | Write `config.toml` | **Recommend hand-rolled**: the schema is two known table shapes (D-27); a ~20-line writer keeps the runtime dep set pure (matches D-22's spirit). If the planner prefers a lib, `tomli-w` is by the `tomllib` author (github.com/hukkin/tomli-w) — seam verdict SUS only because download stats were unresolvable |

**Version verification:** PyPI JSON API queried this session for `pyinstaller` (6.22.3), `pycdlib` (1.22.0), `tomli-w` (1.2.0), `portalocker` (4.4.2, not recommended), `ovid-client` (0.2.0 = ours), `udfpy` (**404 — does not exist on PyPI**; ignore any mention of it).

**Installation:** none for the CLI itself (zero new runtime deps). Release tooling already present in CI. Local dev: `cd ovid-client && ../.venv/bin/pip install -e '.[dev]'` (already editable-installed in the repo-root `.venv`, Python 3.14.10).

## Package Legitimacy Audit

Ran `gsd-tools query package-legitimacy check --ecosystem pypi tomli-w pyinstaller pycdlib` this session. All three returned `SUS` with the single reason `unknown-downloads` (the seam could not resolve PyPI download stats) — not a signal of illegitimacy. All three are already installed/used by this repo or by the wider ecosystem, and `tomli-w`'s repo is the `tomllib` author's own.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| pycdlib | PyPI | mature (1.x since ~2018; 1.22.0 2026-10-09) | n/a (seam) | github.com/clalancette/pycdlib | SUS (stats only) | Approved — existing project dependency |
| pyinstaller | PyPI | mature (6.22.3, 2026-09-12) | n/a (seam) | pyinstaller.org | SUS (stats only) | Approved — already in release.yml |
| tomli-w | PyPI | 1.2.0, 2025-01-15 | n/a (seam) | github.com/hukkin/tomli-w | SUS (stats only) | Optional — recommend hand-rolled writer instead; if used, planner adds `checkpoint:human-verify` per seam policy |
| portalocker | PyPI | 4.4.2, 2026-10-28 | — | github.com/WoLpH/portalocker | (not checked) | Not used — stdlib `fcntl` per D-23 platform scope |
| udfpy | PyPI | — | — | — | 404 | Does not exist — REMOVED from consideration |
| OxideAV/oxideav-bluray | GitHub only (not PyPI) | created 2026-05-17, 2 stars [VERIFIED: GitHub API] | — | github.com/OxideAV/oxideav-bluray | n/a | NOT adopted — too young for a published-contract dependency; note as future BD-ISO option |

**Packages removed due to [SLOP] verdict:** none. **Flagged [SUS]:** pycdlib/pyinstaller/tomli-w (stats-unresolvable by seam; first two are existing deps — no checkpoint needed; tomli-w is optional and gated above).

## Architecture Patterns

### System Architecture Diagram

```
                         ovid scan [PATH] [--wizard|--batch DIR] [--json] [--dry-run]
                                              │
              ┌───────────────────────────────┼───────────────────────────────┐
              ▼ (no PATH)                     ▼ (explicit PATH)               ▼ (--batch DIR)
   drive discovery helper            source = PATH as given            recursive walk: ISOs +
   diskutil / lsblk / sysfs                 │                          VIDEO_TS / BDMV folders
   (0 loaded → no-disc err;                 │                          (D-35, skip junk silently)
    2 loaded → ambiguity err)               │                                   │
              └───────────────┬─────────────┴───────────────<per file>──────────┘
                              ▼
                  ┌─ source resolution (D-11) ─┐
                  │ folder/VIDEO_TS|BDMV → use │        ISO file → pycdlib (D-05)
                  │ mount point    → use       │        BD ISO  → per-file fail (R-01)
                  │ raw device     → MOUNT     │
                  └──────────┬─────────────────┘
                             ▼  (raw device only)
                  mount helper (ovid/mount.py):  busy-check (lsof/fuser, D-12)
                  → udisksctl mount | diskutil mount → timeout/--wait (D-09)
                  → failure ⇒ rich panel + per-OS fix + exit class (D-01/D-03)
                             ▼
                  _open_disc / _detect_and_fingerprint   ← EXISTING (cli.py)
                             ▼
                  normalize_disc_structure → build_submit_payload  ← EXISTING
                  (carries bdmt disc_label + MPLS chapters = CLI-04)
                             ▼
                  OVIDClient.lookup(fp) ── found ──► rich entry card (D-36) ─► exit 0
                             │ miss
              ┌──────────────┴───────────────┐
              │ no creds (D-16)              │ creds
              ▼                              ▼
      print would-be payload         --wizard? ──yes──► _tmdb_search_flow +
      exit 0, json status=pending     │                 edition/disc#/set steps (reuse `submit`)
      ─► hint "run ovid login"        ▼ no
                              POST /v1/disc (auto, D-29: never guessed TMDB)
                              429 → Retry-After/backoff (D-33)
                                      ▼
                              submitted card + entry URL (D-30/D-36)
                                      ▼
                  mount cleanup (D-10): unmount what WE mounted; --eject also ejects
```

### Recommended Project Structure (new files under the existing package)

```
ovid-client/src/ovid/
├── cli.py              # extend group: scan/login/logout/whoami commands (thin wiring only)
├── scan.py             # NEW: scan orchestration — auto/wizard/batch, stage progress, batch walk
├── mount.py            # NEW: platform adapters — discover/mount/unmount/eject (subprocess, injectable)
├── errors.py           # NEW: exit-code constants + ScanError classes + --json error payload builders
├── config.py           # NEW: config.toml load/save (tomllib read, hand-rolled writer), precedence (D-14),
│                       #      0600 + atomic replace + fcntl lock (D-17/D-27/D-28)
├── login.py            # NEW: localhost-callback OAuth flow (http.server + webbrowser + state param)
├── readers/…           # UNCHANGED — folder/iso/drive/bd_folder already cover D-11 source types
├── submission.py …     # UNCHANGED — CLI-04 rides on disc_label/region_code [VERIFIED: submission.py:58-63]
ovid-client/tests/
├── test_cli_scan.py    # CliRunner auto/wizard/batch (patch OVIDClient + mount seam)
├── test_cli_login.py   # fake OAuth server on 127.0.0.1 ephemeral port; config write assertions
├── test_config.py      # precedence, per-server tables, 0600, lock, corrupt-file tolerance
├── test_mount.py       # stubbed subprocess runs (fake udisksctl/diskutil transcripts)
├── test_errors.py      # exit-code contract table test (published-contract guard)
docs/installation.md    # NEW (Wave 0) + mkdocs.yml nav entry (D-45)
docs/cli-reference.md   # extend with scan/login/logout/whoami
```

### Pattern 1: One source model, detection reused — never re-detect in scan

`scan` accepts exactly what `fingerprint` accepts by delegating to the existing helpers — `_open_disc(path)` (BD-vs-DVD by BDMV presence) and `open_reader` (block device→DriveReader, `.iso`→ISOReader, folder→Folder/BDFolder) [VERIFIED: cli.py:287-295; readers/__init__.py:74-112]. The ONLY new detection is "is this a raw block device that needs mounting first" (`stat.S_ISBLK`, same check DriveReader already does [VERIFIED: drive.py:38-43]) — mount it, then re-enter with the mount point. This keeps D-11's promise that scan/fingerprint/submit accept identical sources and prevents detection-logic forks.

### Pattern 2: Mount helper as an injectable seam (the testability decision)

All OS interaction lives in `mount.py` behind three functions — `discover_drive() -> Device | None`, `mount(device) -> MountPoint`, `unmount(device, eject: bool)` — each a thin `subprocess.run([...], check=False)` wrapper returning structured results (exit code + parsed stdout). Commands: Linux `udisksctl mount --block-device <dev>` (parse `Mounted … at <path>`), macOS `diskutil mount <diskNode>`. Tests monkeypatch **these three functions** (or `subprocess.run` at `ovid.mount.subprocess.run`) with canned transcripts — never a real device. This is the discretion item "fake devices, stub udisks/diskutil" made concrete, and it is what makes CLI-01/03 testable in CI where no optical drive exists.

### Pattern 3: Exit-code + JSON contract module (D-03 is a published contract)

Define once in `errors.py`, import everywhere, and pin with a table test that asserts every class has a unique code and the `--json` error shape (`{"ok": false, "error": {"class": "no_disc", "message": …, "fix": …}}` — names are the agent's discretion per CONTEXT.md, but freeze them in the first plan and never renumber). Recommended numeric layout (discretion area): `0` success-every-state (D-37); `2` click usage errors (default); `10` no disc; `11` unreadable/parse failure; `12` data disc; `13` mount refused; `14` drive busy; `15` multi-drive ambiguity; `20` batch had failures (per-file states still in JSON). **Pending-login = exit 0** (see Open Question 4 for the D-16/D-37 conflict resolution). `fingerprint`'s current blanket `sys.exit(1)` stays untouched for back-compat; only `scan` adopts the new table — document that both exist.

### Pattern 4: Wizard = existing submit flow, not a second implementation

`scan --wizard` runs fingerprint → `_tmdb_search_flow` → edition/disc#/total → set membership → submit — the exact step sequence already in `submit` [VERIFIED: cli.py:120-262, incl. D-12 set prompt and `client.search_sets`/`create_set`]. Refactor that body into a callable `run_wizard(console, client, disc, region) -> payload` used by BOTH `submit` and `scan --wizard`; CLI-02 then inherits Phase-2/3 decisions (set membership prompt, edition handling) for free. Phase-2 CONTEXT D-11's edition autocomplete list, if not yet in `submit`, stays out of scope — do not add it under cover of this phase.

### Anti-Patterns to Avoid

- **Mounting ISOs or using sudo/mount(8):** D-01/D-05/D-07 forbid it; the existing pycdlib ISO path is sudo-free for everything it can parse.
- **`shell=True` or f-string shell for mount commands:** device paths and volume labels are user/attacker-influenced strings; subprocess list-args only.
- **Guessing TMDB in auto mode:** D-29 is a costly-reversibility decision — auto-submit posts NO release identity (title/year stay empty; entry lands `unverified`).
- **Client-side fingerprint re-derivation in scan:** reuse `DiscIdentitySet` via `_disc_identity_set(disc)` exactly as `fingerprint`/`submit` do [VERIFIED: cli.py:316-320] so alias submission (`dvdread1-*`, Tier-2) keeps working without touching the format-agnostic API.
- **Creating a new release workflow file without updating PyPI trusted-publishing config:** filename-bound (see Release Plumbing).
- **Writing config.toml with `tomllib`:** it is read-only by design (D-22's wording is deliberate); pair it with the tiny writer, and always `os.replace` a temp file created `0o600`.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Mounting/ejecting as non-root | Custom ioctl/ioctl-equivalent or setuid helper | `udisksctl` / `diskutil` subprocess | polkit/Gatekeeper already model this; D-01 chose it |
| OAuth localhost callback + PKCE-ish state | A daemon, a keyring, a device-code server | stdlib `http.server` one-shot listener + `secrets.token_urlsafe` state | gh/cargo/gcloud all do the one-shot listener; a second flow doubles the attack surface |
| TOML read | regex/parser hacks | stdlib `tomllib` | D-22 |
| Disc structure/parse for scan | new parsers in scan.py | existing `_open_disc`/`normalize_disc_structure`/`build_submit_payload` | CLI-04 already rides these |
| 429/backoff | ad-hoc sleep loops | one shared `_post_with_retry` honoring `Retry-After` (D-33 caps + N-attempts are the discretion knobs) | batch correctness (D-32 "always finish the run") depends on one retry path |
| CLI tests against devices | real drives / real mounts | mount-seam monkeypatch + synthetic pycdlib ISOs | CI has no drives; synthetic ISOs are byte-deterministic (see Validation Architecture) |
| Release identity for auto mode | fuzzy-title inference from disc label | none — D-29 forbids any auto TMDB link | community-data pollution at 500-disc seeding scale |

**Key insight:** every "hard" part of this phase (disc parsing, payload building, wizard UX, alias submission, rate-limit-tolerant client) already exists and is tested; the phase's risk lives entirely in the NEW seams — OS mount behavior, the login redirect contract, and the release pipeline — which is exactly where the validation architecture below concentrates.

## Common Pitfalls

### Pitfall 1: The login redirect is rejected by the production API's allowlist
**What goes wrong:** `ovid login` opens the browser, GitHub auth succeeds, and the browser lands on an error page — the API refuses the CLI's `web_redirect_uri=http://127.0.0.1:<port>/cb` with `400 invalid_redirect_uri`.
**Why it happens:** `finalize_auth` only 302s the JWT to `web_redirect_uri` after `_validate_web_redirect_uri` matches its host against `CORS_ORIGINS` — production sets `CORS_ORIGINS=https://oviddb.org` [VERIFIED: api/app/auth/routes.py:83-112; docker-compose.prod.yml:72 `CORS_ORIGINS: ${CORS_ORIGINS:-https://oviddb.org}`]. A loopback CLI callback host matches nothing. The allowlist is deliberately fail-closed (SEC-hardening shipped in v0.2.0).
**How to avoid:** Plan an explicit, security-reviewed API task: accept loopback hosts (`http://127.0.0.1:<port>` / `http://localhost:<port>`) as a *separate* rule for CLI redirects (bind the listener to 127.0.0.1, require the CSRF `state` param, one-shot listener). Alternatively for launch: ship the paste-a-token path (D-15's headless fallback) as the primary documented flow and land the loopback rule behind it. Do NOT "fix" it by telling self-hosters to widen `CORS_ORIGINS` — that reopens the exfiltration hole the allowlist closes.
**Also correct D-15's reversibility note:** the OAuth *provider* apps are registered against the API's own `/v1/auth/<provider>/callback` — already live; the localhost leg is OVID-to-CLI, not provider-facing. Swapping the CLI leg therefore does NOT require re-registering provider apps. The costly part is only the public contract of the callback shape.
**Warning signs:** login tests pass against `.env.example` CORS (`http://localhost:3000` happens to look loopback-ish) but a staging run with production CORS fails; nobody tests login against a non-loopback CORS config.

### Pitfall 2: BD ISOs and macOS BD discs silently become "corrupt file" noise
**What goes wrong:** `--batch` over a mixed ISO library marks every Blu-ray ISO `failed: not a valid ISO` (pycdlib's PVD error), and a macOS user scanning a real BD gets "mount refused" with no useful next step.
**Why it happens:** pycdlib cannot parse pure-UDF volumes at all (R-01), and `ISOReader.__init__` wraps that into a generic `ValueError: Cannot open ISO image` [VERIFIED: readers/iso.py:24-29]. D-05 mandates per-file reporting with no mount fallback — correct, but only useful if the message *names the real cause*.
**How to avoid:** Detect the BD case (UDF-only volume / `.m2ts`-style layout hints) and emit the distinct `unparseable-bd` failure class with the D-01-style fix text ("Blu-ray ISOs need a mount-capable Linux box or a rip to a BDMV folder; see docs/installation.md"). Cover it with a fixture test asserting the message names Blu-ray/UDF, not "corrupt".
**Warning signs:** batch summary shows a wall of identical `Cannot open ISO image` lines during the founder's 500-disc seeding run.

### Pitfall 3: `--json` success/error shape drifts between commands, freezing the wrong contract
**What goes wrong:** `fingerprint --json` today emits a bare result dict on success and prints plain `Error: …` to stderr with exit 1 on failure [VERIFIED: cli.py:29-44] — no JSON on errors. If `scan --json` invents a different envelope, ARM/wrapper authors get two contracts and D-03's "consistent with fingerprint --json" is violated on day one; changing either after publication is the costly reversal D-03 warns about.
**How to avoid:** Define the envelope in `errors.py` (Pattern 3), document it in `docs/cli-reference.md` **in the same plan as the code**, and add the table test pinning codes+fields. Keep `fingerprint`'s existing success payload byte-identical; if its *error* output should adopt the envelope, make that an explicit, separately-documented change (it technically alters a shipped behavior — flag for the planner rather than sneaking it in).
**Warning signs:** two different JSON key spellings for "fingerprint" or "status" across example outputs in the docs.

### Pitfall 4: Release-tag pattern collides with the repo-wide release
**What goes wrong:** Adding `ovid-client-v*` naively to `release.yml` either (a) doesn't trigger (pattern `v*` doesn't match — verified above), or (b) if the planner instead bumps the repo tag `v0.3.0`, the *existing* workflow fires docker+web+PyPI+binaries+`--prerelease` release as one bundle, and `gh release create` fails or double-creates because a release for that tag already exists / has the wrong assets.
**How to avoid:** Per Release Plumbing: client-only path gated on tag prefix inside `release.yml`; keep `--prerelease` only if that's still wanted for 0.3.0 RC builds (D-40 says *public* release — the planner should drop `--prerelease` for the final tag or plan an RC-then-final sequence). Decide where 0.3.0's *repo* release notes vs. the client release's notes come from (release.yml currently pulls CHANGELOG.md by version [VERIFIED: release.yml:240-247]).
**Warning signs:** a dry-run tag push on a fork shows docker images being rebuilt for a client-only bump.

### Pitfall 5: Universal2 binary quietly becomes arm64-only (or the job silently rots)
**What goes wrong:** D-42 promises macOS *universal2*, but PyInstaller produces an binary for the interpreter's arch; CI's setup-python on `macos-latest` is arm64-only, so the artifact labeled "universal2" is arm64-only, and Intel Mac users get `Bad CPU type`.
**Why it happens:** universal2 PyInstaller builds need a universal2 CPython (python-build-standalone provides one) — not the runner's stock interpreter [ASSUMED mechanism].
**How to avoid:** Either plan the python-build-standalone step explicitly, or change D-42 to "macOS arm64 + pip for Intel" (owner call — Open Question 2). The smoke test should run the produced binary (`./ovid fingerprint --help`) — it already does [VERIFIED: release.yml:202-204] — which on an arm64 runner cannot catch the Intel gap; say so in the release-notes template.
**Warning signs:** release asset named `*universal2*` produced by a job that never invokes `lipo`/`arch -arch`.

### Pitfall 6: Config file races and permission slips
**What goes wrong:** Two concurrent `ovid scan --batch` invocations (or a scan during login) interleave config writes → half-written TOML; or the file is created with default umask (0644) before the chmod, briefly world-readable with a live token in it.
**How to avoid:** D-17/D-28: create the temp file with `os.open(..., 0o600)` *at creation*, write, fsync, `os.replace`; hold `fcntl.flock` on a sidecar lock file around reload-modify-write. Test with two threads/processes and assert 0600 + valid TOML after.
**Warning signs:** `ls -l ~/.config/ovid/config.toml` shows 0644 after a real login on a default-umask shell.

### Pitfall 7: Batch "finish the run" breaks on the first exception path
**What goes wrong:** D-32 says always finish; the natural implementation forgets that `OVIDClient._raise_for_status` throws `click.ClickException` [VERIFIED: client.py:135-147] and an uncaught one aborts the whole batch, or the dedupe set (D-31) records a fingerprint for a file that then *failed*, masking a legitimate later submission.
**How to avoid:** Wrap the per-file pipeline in one try/except that maps every exception to a failure row; add to the dedupe map only after a fingerprint is successfully *computed*; test with a failing-midway fake client (`side_effect=[ok, Boom, ok]`).
**Warning signs:** batch exit code 1 with 37 of 50 files unprocessed.

### Pitfall 8: Default API URL change breaks the shipped behavior + tests
**What goes wrong:** D-19 changes the no-config default from `http://localhost:8000` [VERIFIED: client.py:26-31] to `https://oviddb.org`. Existing test asserts `OVIDClient` is constructed with specific kwargs [VERIFIED: tests/test_cli_lookup.py:89]; ARM's local-dev flows and the repo's E2E tests rely on `OVID_API_URL`; and a user with a stale local API running will now unknowingly hit production if the precedence is mis-ordered (D-14: flags > env > config > default).
**How to avoid:** Implement precedence exactly once in `config.py` and have `OVIDClient.__init__` consume the resolved value; update `.env.example` notes and `docs/cli-reference.md` env table; audit E2E tests (`PYTHONPATH=api python -m pytest tests/` at repo root) for implicit-default reliance.
**Warning signs:** CI E2E job starts calling oviddb.org; `grep -rn "localhost:8000" docs/` still shows the old default.

## Code Examples

### Login: one-shot localhost OAuth listener (D-15/D-26; stdlib only)
```python
# ovid/login.py — shape only; API-side allowlist change is a prerequisite (Pitfall 1)
import http.server, secrets, threading, webbrowser, urllib.parse

def cli_login(api_url: str, provider: str = "github") -> str:
    state = secrets.token_urlsafe(24)
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state:
                self.send_response(400); self.end_headers(); return
            result["token"] = q.get("token", [""])[0]        # API appends ?token=<jwt>
            self.send_response(200); self.end_headers()
            self.wfile.write(b"You can close this tab — ovid login complete.")
        def log_message(self, *a): pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)   # ephemeral port, loopback-only
    port = srv.server_address[1]
    cb = f"http://127.0.0.1:{port}/cb"
    url = f"{api_url}/v1/auth/{provider}/login?web_redirect_uri={urllib.parse.quote(cb, safe='')}"
    print(f"Opening browser. If nothing opens, visit:\n  {url}\n(callback port {port})")   # D-26
    webbrowser.open(url)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.2}).start()
    timeout = 300
    while not result.get("token") and timeout > 0:
        threading.Event().wait(0.2); timeout -= 0.2
    srv.shutdown()
    if not result.get("token"):
        raise LoginTimeout()
    return result["token"]
```
Source for the redirect mechanics: `finalize_auth` appends `token=<jwt>` and 302s to `web_redirect_uri` [VERIFIED: api/app/auth/routes.py:202-214]. (The API's `login` routes take `web_redirect_uri` as a query param [VERIFIED: routes.py:225, 394, 526, 655, 726].)

### JWT expiry without the server (D-25)
```python
import base64, json, time

def jwt_exp(jwt_str: str) -> float | None:
    """Display-only decode of the stored JWT's exp claim. NOT validation —
    the API remains the only authority (deps.py 401 expired_token)."""
    try:
        payload = jwt_str.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return float(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    except Exception:
        return None

def expiry_warning(jwt_str: str) -> str | None:
    exp = jwt_exp(jwt_str)
    if exp and 0 < exp - time.time() < 7 * 86400:      # D-25's <7d, discretion-tunable
        return "OVID login expires in " + str(round((exp - time.time()) / 86400, 1)) + " days — run `ovid login`"
    return None
```

### Mount helper (D-01; Linux branch — macOS mirrors with diskutil)
```python
# ovid/mount.py — injectable seam; tests monkeypatch subprocess.run here
import re, shutil, subprocess, sys

def mount(device: str, timeout: int = 30) -> str:
    """Mount a raw device sudo-free. Returns the mount path. Raises MountRefused."""
    if sys.platform == "darwin":
        cmd = ["diskutil", "mount", device]
        pat = re.compile(r"^(?:Volume .*? )?mounted at (/.)", re.M)
    else:
        if not shutil.which("udisksctl"):
            raise MountRefused("udisks2 not installed", fix="sudo apt install udisks2  # then retry; see docs/installation.md")
        cmd = ["udisksctl", "mount", "--block-device", device]
        pat = re.compile(r"Mounted \S+ at (/\S+)")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)  # list args, never shell
    m = pat.search(r.stdout)
    if r.returncode != 0 or not m:
        raise MountRefused(r.stderr.strip() or r.stdout.strip())
    return m.group(1)
```
[CITED: udisks `udisksctl(1)` man page for command/property names; Apple `diskutil(8)` man page for mount/unmount/eject.]

### Config: read with tomllib, precedence D-14, tables D-27
```python
# ovid/config.py
import os, tomllib, pathlib

def config_path() -> pathlib.Path:
    base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return pathlib.Path(base) / "ovid" / "config.toml"

def resolve_credentials(api_url_flag, token_flag, api_url: str) -> tuple[str, str | None]:
    # precedence: flags > env > file (D-14); per-server token tables (D-27)
    url = api_url_flag or os.environ.get("OVID_API_URL") or _file_default_api() or "https://oviddb.org"  # D-19
    token = token_flag or os.environ.get("OVID_TOKEN") or _server_token(url)     # [servers."https://oviddb.org"] token = "…"
    return url, token

def load() -> dict:
    p = config_path()
    if not p.exists():
        return {}
    with open(p, "rb") as f:
        return tomllib.load(f)      # stdlib, read-only (D-22)
```

### Batch skeleton (D-31…D-35, D-37)
```python
# ovid/scan.py
def run_batch(root: str, recursive: bool, ...) -> int:
    seen: dict[str, str] = {}          # fingerprint -> first file (D-31)
    counts = collections.Counter()
    for path in walk_sources(root, recursive):        # ISOs + VIDEO_TS/BDMV dirs (D-35)
        try:
            outcome = scan_one(path, ...)             # never raises (Pitfall 7)
        except Exception as exc:                      # last-resort net
            outcome = FileOutcome.failed(path, exc)
        if outcome.duplicate_of:
            counts["duplicate"] += 1; print_line(f"dup of {outcome.duplicate_of}", path)
        else:
            seen.setdefault(outcome.fingerprint, path)
            counts[outcome.status] += 1               # known | miss_submitted | pending_login | failed
            print_line(outcome.status, path)
    print_summary(counts)                              # D-32
    return EXIT_OK if counts["failed"] == 0 else EXIT_BATCH_HAD_FAILURES
```

### CliRunner test with the mount seam (Validation-ready)
```python
# tests/test_cli_scan.py — mirrors test_cli_lookup.py's patch pattern [VERIFIED: tests/test_cli_lookup.py:11-14,50-60]
from unittest.mock import patch, MagicMock
from click.testing import CliRunner
from ovid.cli import main
import ovid.errors as E

def test_scan_raw_device_mounts_then_submits(tmp_path):
    with patch("ovid.mount.discover_drive", return_value="/dev/sr0"), \
         patch("ovid.mount.mount", return_value=str(bd_folder_fixture)), \
         patch("ovid.client.OVIDClient") as MC:
        MC.return_value.lookup.return_value = None            # miss
        MC.return_value.submit.return_value = {"status": "unverified", "fingerprint": "dvd1-x"}
        r = CliRunner().invoke(main, ["scan", "/dev/sr0", "--json"])
    assert r.exit_code == 0                                   # D-37
    assert json.loads(r.output)["status"] == "miss_submitted"

def test_no_disc_exit_code():
    with patch("ovid.mount.discover_drive", return_value=None):
        r = CliRunner().invoke(main, ["scan"])
    assert r.exit_code == E.EXIT_NO_DISC                      # pinned by test_errors.py contract table
```

## State of the Art

| Old (PROJECT.md / CONTEXT.md assumption) | Current reality (verified this session) | Impact |
|--------------|------------------|--------------|
| "JWT (1-hour access, 30-day refresh)" (PROJECT.md §Constraints) | Single 30-day HS256 JWT; no refresh tokens exist [VERIFIED: jwt.py + grep] | D-15/D-25/D-28 CLI semantics re-planned; no sliding sessions this phase |
| "ovid logout calls server-side revocation" (D-20) | No revoke/logout endpoint exists [VERIFIED: grep api/app] | D-20 degrade path becomes the plan |
| PyPI name unclaimed (STATE.md blocker) | `ovid-client` 0.2.0 already published by this project via CI [VERIFIED: PyPI + Actions runs] | Reserve-name task removed; trusted-publishing config becomes the thing to protect |
| D-15: provider apps must register localhost redirect (costly) | Provider redirect = API's own callback (already registered); localhost leg is OVID-internal | The costly-reversibility framing shrinks; the real blocker is the CORS allowlist (Pitfall 1) |
| pycdlib "reads ISO 9660/UDF" (iso.py docstring, D-05 assumption) | Bridge-format UDF only; BD pure-UDF unsupported since 2019 [CITED: pycdlib#19] | D-08 fallback branch locked; BD ISO = per-file failure class |
| macOS UDF: "cannot mount BD UDF 2.5" (D-08 premise) | Authoritative table claims macOS 10.5+ reads UDF ≤2.60; community reports contradict for BD-ROM metadata-partition discs | Empirical check on owner's Mac; plan the fallback either way (Open Question 1) |

**Deprecated/outdated:**
- STATE.md blocker "PyPI name `ovid-client` not yet registered" — stale, close it.
- PROJECT.md constraint "JWT (1-hour access, 30-day refresh)" — contradicts shipped code; planner should note the correction rather than code to the stale line.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `/dev/sr0` is `root:cdrom 0660` on Ubuntu/Debian (raw-read needs cdrom group; mount via udisks does not) | R-05, install docs | Install docs give wrong group advice on Fedora/openSUSE → user confusion; verify wording per-distro when writing CLI-06 docs |
| A2 | `udisksctl info -b … -p IdOpticalDisc` / sysfs paths are the right disc-presence probes | R-05 | Drive auto-discovery (D-02/D-06) mis-detects; mount-seam tests unaffected (they stub the seam); verify on a Linux box before shipping discovery |
| A3 | macOS `/dev/*` block nodes are group-`operator` and raw-read-without-sudo is unreliable | R-05 | macOS raw path fails differently than the error text predicts — mitigated by making mount path the designed macOS route |
| A4 | macOS cannot mount commercial BD-ROM UDF 2.5 (BDMT metadata partitions) despite the 2.60-read table claim | Open Question 1 | If it CAN mount, the macOS BD error branch is unnecessary work (harmless); if it can't, the fallback is already the plan |
| A5 | Universal2 PyInstaller requires a universal2 CPython (python-build-standalone) on the runner | Pitfall 5 | If plain `--target universal2` works on stock setup-python, CI cost is lower; planner verifies before committing the matrix |
| A6 | click's usage-error exit code 2 stays free of collision with the new table (10+) | Pattern 3 | Wrapper scripts conflate usage errors with disc failures — avoided by keeping classes ≥10 |
| A7 | `fingerprint`'s current exit-1-for-everything is depended on by nobody (no ARM scripts branch on it) | Pattern 3 / Pitfall 3 | Changing it later breaks an unknown wrapper — reason we freeze `fingerprint` behavior untouched |
| A8 | `web_redirect_uri` query-param flow works unchanged for a CLI listener once the allowlist accepts loopback (session cookie on API domain still set) | Pattern/Examples | If authlib's server-side session cookie blocks the cross-site browser round-trip, login needs a small API redesign — test the spike early |

## Open Questions (RESOLVED)

All five resolved by the owner in the plan-phase pass (2026-11-30). Authoritative source: `05-CONTEXT.md` §Owner Resolutions (R-D1…R-D5); each resolution below also names the plans that encode it. Implementers: do not re-litigate — the resolutions are locked.

1. **Can macOS actually mount a commercial BD-ROM (UDF 2.5 + metadata partition)?**
   - What we know: mkudffs(8)'s OS table lists macOS 10.5+ reading UDF up to 2.60 [CITED]; community threads (MakeMKV forum 2025+, Apple discussions) report UHD/BD discs failing to read on current macOS; third-party UDF kexts exist for exactly this gap [CITED: websearch results]; D-08's premise sides with the reports.
   - What's unclear: whether *DVD-UDF* vs *BD-ROM-UDF* is the real dividing line on Sequoia/Tahoe, per drive model.
   - Recommendation: 10-minute owner experiment (insert BD, `diskutil mount`); plan the D-08 fallback branch regardless, so the answer only deletes code, never adds it.
   - **RESOLVED → R-D5:** No hardware-experiment gate. The no-mount fallback path is planned as **primary-on-macOS** for Blu-ray UDF 2.5; real-hardware behavior is verified during execution/UAT. Encoded in plan 02 (mount seam's macOS BD branch, `mount_refused` fix text) and plan 07 (launch verification).
2. **D-42 macOS universal2 vs. arm64-only.** Existing CI ships arm64-only; universal2 needs the python-build-standalone detour (A5). Recommendation: ship `ovid-macos-arm64.tar.gz` for 0.3.0, revisit universal2 at 0.4; needs owner sign-off since D-42 named universal2.
   - **RESOLVED → R-D3:** Ship a **universal2** macOS binary (Apple Silicon + Intel) on the 0.3.0 GitHub Release; the python-build-standalone route is taken and `lipo -archs` verification gates the asset name. Encoded in plan 06 Task 2 (universal2 leg + honest-naming prohibition).
3. **Where does the loopback-redirect API change land?** Required for `ovid login` to work against production (Pitfall 1). Options: (a) security-reviewed allowlist rule in `_validate_web_redirect_uri` this phase; (b) launch with documented token-paste login, ship (a) as fast-follow. Recommendation: (a) — it is ~20 lines + tests and the phase's flagship moment is one-command login.
   - **RESOLVED → R-D2:** Option (a). The production API's loopback-redirect `CORS_ORIGINS` allowlist change **lands in this phase** as its one required API change; paste-a-token remains the documented fallback path. Encoded in plan 04 (loopback allowlist rule + deploy note for the phase handoff).
4. **D-16 vs D-37 contradiction on pending-login exit code.** D-16: "exit with the dedicated pending-login code"; D-37: "exit 0 for ALL successes (known / submitted / pending-login)". Recommendation: D-37 wins (it is the explicit success-contract decision and names pending-login); `--json` carries `"status": "pending_login"`; no dedicated non-zero code. Planner should record the resolution so implementers don't re-litigate.
   - **RESOLVED → R-D1:** D-37 wins. Pending-login exits **0**; non-zero codes stay strictly for failures; `--json` carries `"status": "pending_login"`. Encoded in plan 01 (frozen exit-code table) and plan 06 Task 3 (cli-reference exit-code table).
5. **Is the 0.3.0 GitHub Release `--prerelease`?** release.yml hard-codes `--prerelease` [VERIFIED: release.yml:254]; D-40 calls 0.3.0 the *public* release. Planner decides RC-then-final vs. dropping the flag.
   - **RESOLVED → R-D4:** The 0.3.0 GitHub Release is a **full release** — `--prerelease` is dropped from the client release flow (the repo-tag `v*` job keeps its existing prerelease handling untouched). Encoded in plan 06 Task 2 (`release-client` job, no `--prerelease`).

## Environment Availability

Audited on the owner's Mac (darwin, this session):

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| diskutil | macOS mount/eject (D-01/D-04) | ✓ | system | — |
| drutil | tray eject (D-04 `--eject`) | ✓ | system | `diskutil eject` |
| udisksctl | Linux mount (D-01) | ✗ (macOS host) | — | Linux-only code path; CI/stubbed tests cover it |
| lsblk | Linux discovery (D-02) | ✗ (macOS host) | — | Linux-only code path |
| lsof / fuser | busy check (D-12) | ✓ | system | skip silently per D-12 |
| gh CLI | release/asset verification | ✓ | 2.106.0 | — |
| python `.venv` + editable ovid-client | dev/test loop | ✓ | 3.14.10 | — |
| pytest | client tests | ✓ | 9.0.2 | — |
| build (PEP 517) | wheel/sdist locally | ✓ | installed | — |
| pyinstaller | local binary smoke | ✗ | — | CI-only build is fine; `pip install pyinstaller` if needed |
| xcrun (signing toolchain, D-39) | optional notarization | ✓ | 72 | unsigned + quarantine xattr note (D-39 default) |
| twine | manual PyPI publish | ✗ | — | not needed — OIDC trusted publishing (verified live) |
| pycdlib (runtime) | ISO fixtures + DVD reads | ✓ | 1.14.0 (PyPI latest 1.22.0) | pin stays `>=1.14` |

**Missing dependencies with no fallback:** none blocking (udisksctl/lsblk are Linux-by-design).
**Missing dependencies with fallback:** pyinstaller local (CI builds); twine (OIDC).

## Validation Architecture

`workflow.nyquist_validation: true` in `.planning/config.json` → this section required.

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.0.2 (repo-root `.venv`, Python 3.14.10; ovid-client editable-installed) |
| Config file | `ovid-client/pyproject.toml` `[tool.pytest.ini_options]` (markers: `real_disc`) [VERIFIED: pyproject.toml:51-54] |
| Quick run command | `cd ovid-client && ../.venv/bin/python -m pytest tests/ -x -q` |
| Full suite command | `cd ovid-client && ../.venv/bin/python -m pytest tests/ -v --tb=short` |
| Verified baseline | **276 passed, 16 skipped in 0.54 s** (run this session) — the 16 skips are `real_disc`/live-API tests |
| API-side (if login allowlist task lands) | `cd api && ../.venv/bin/python -m pytest tests/ -q` |

Client package has its own `tests/` and no separate venv — it runs on the root `.venv` (and CI installs `pip install -e '.[dev]'` per-job [VERIFIED: ci.yml:14-35]).

### Phase Requirements → Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| CLI-01 | `scan <device>`: discover→mount→fingerprint→lookup→auto-submit; `--json` states; mount/eject cleanup | unit (mount seam stubbed, `OVIDClient` mocked) | `cd ovid-client && ../.venv/bin/python -m pytest tests/test_cli_scan.py -x` | ❌ Wave 0 |
| CLI-01b | Real DVD ISO end-to-end without any OS interaction: generate a synthetic VIDEO_TS ISO with pycdlib (bridge format) from `conftest.make_vmg_ifo`/`make_vts_ifo` blobs, then `scan <iso> --dry-run` → exit 0, payload in stdout | unit | same file, `test_scan_generated_iso_dry_run` | ❌ Wave 0 (fixture helper `make_test_iso()` — new) |
| CLI-02 | `scan --wizard` prompts TMDB→edition→disc#→set, then submits; reuses `_tmdb_search_flow` | unit (CliRunner `input=` script, mock client/tmdb) | `… pytest tests/test_cli_scan.py -k wizard -x` | ❌ Wave 0 |
| CLI-03 | `--batch`: recursive walk, in-run dedupe, per-file statuses, always-finish, summary counts, exit 0/EXIT_BATCH_HAD_FAILURES, 429 backoff (fake clock) | unit | `… pytest tests/test_cli_scan.py -k batch -x` | ❌ Wave 0 |
| CLI-04 | Auto-submit payload contains bdmt `disc_label` + MPLS chapter timestamps for a synthetic BDMV fixture (reuse `conftest_bd.py` MPLS builders + a fixture `bdmt_AV.xml`) | unit | `… pytest tests/test_submission.py tests/test_bdmt_parser.py -x` (add one scan-level assertion) | partly ✅ (parsers) / scan-level assert ❌ Wave 0 |
| CLI-05 | `python -m build` produces wheel+sdist; `twine check` clean; version/`requires-python` == 0.3.0/>=3.11; `ovid --version`/entry point resolves | build gate (CI + local) | `cd ovid-client && ../.venv/bin/python -m build && ../.venv/bin/python -m twine check dist/*` (twine: add to CI job) | ❌ Wave 0 (CI step in release workflow) |
| CLI-05b | Binary smoke per matrix leg | CI | existing smoke `./ovid-* fingerprint --help` [VERIFIED: release.yml:202-204] + new `… scan --help` | ✅ extend |
| CLI-06 | `mkdocs build --strict` passes with `installation.md` in nav; README 30-second path matches docs | doc build gate | `mkdocs build --strict` (already CI job `docs-build` [VERIFIED: ci.yml:124-133]) | ❌ Wave 0 (`docs/installation.md` + nav entry) |
| Cross-cutting | Exit-code/JSON contract table frozen (D-03) | unit | `… pytest tests/test_errors.py -x` | ❌ Wave 0 |
| Cross-cutting | Config precedence/per-server/0600/lock/corrupt-file | unit | `… pytest tests/test_config.py -x` | ❌ Wave 0 |
| Cross-cutting | login flow (fake OAuth server on 127.0.0.1, state param, timeout, config write) | unit | `… pytest tests/test_cli_login.py -x` | ❌ Wave 0 |
| Cross-cutting | mount helpers parse real udisksctl/diskutil transcripts | unit | `… pytest tests/test_mount.py -x` | ❌ Wave 0 |

Manual-only (justified): physical DVD/BD insert scan (needs hardware — cover via owner UAT checklist with `--wait`/`--eject` loop); macOS BD mount question (Open Question 1 experiment). Everything else above runs headless.

### Sampling Rate
- **Per task commit:** `cd ovid-client && ../.venv/bin/python -m pytest tests/ -x -q` (< 1 s today; keep under ~10 s)
- **Per wave merge:** `cd ovid-client && ../.venv/bin/python -m pytest tests/ -v --tb=short` **plus** `cd api && ../.venv/bin/python -m pytest tests/ -q` if any API task (login allowlist) landed
- **Phase gate:** full client + api + E2E (`PYTHONPATH=api python -m pytest tests/` from repo root) + `mkdocs build --strict` green before `/gsd-verify-work`

### Wave 0 Gaps
- [ ] `ovid-client/tests/test_cli_scan.py` — CLI-01/02/03 (+ scan-level CLI-04 assertion)
- [ ] `ovid-client/tests/test_cli_login.py`, `test_config.py`, `test_mount.py`, `test_errors.py` — auth/config/mount/contract
- [ ] `make_test_iso()` helper in `conftest.py` — writes synthetic IFO blobs into a VIDEO_TS layout and masters a **pycdlib bridge-format ISO** (pycdlib can *write* what it can read — the same fact that blocks BD reads guarantees DVD fixtures are generatable) [CITED: pycdlib docs/issue #19 bridge scope]
- [ ] `docs/installation.md` + `mkdocs.yml` nav entry (CLI-06; site nav currently has no Installation page [VERIFIED: mkdocs.yml:33-49])
- [ ] CI: `twine check` step in the PyPI job (cheap gate before publish)
- No framework install needed (pytest detected; editable install present)

## Security Domain

`workflow.security_enforcement: true`, ASVS L1.

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes | Existing API JWT flow; CLI stores bearer token 0600 (D-17); `401 expired_token` → re-login (no token refresh exists — R-02) |
| V3 Session Management | yes (login leg) | One-shot loopback listener, ephemeral port, CSRF `state` param, token never logged (mask in any debug output) |
| V4 Access Control | no new surface | Write endpoints already Bearer-gated server-side; CLI adds no privilege model |
| V5 Input Validation | yes | Path/device args validated by stat before touching helpers; batch `os.walk(followlinks=False)` (default) to dodge symlink loops; TOML load wrapped in try→"corrupt config" error, never crash |
| V6 Cryptography | no new crypto | Reuse API-issued JWT verbatim; **do not** hand-roll token signing/verification client-side (display-only decode, Pitfall code comment) |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Command injection via device paths / volume labels in mount helpers | Tampering | subprocess list-args, no `shell=True`; never interpolate into a shell string |
| JWT exfiltration through open-redirect `web_redirect_uri` | Information Disclosure | Server-side allowlist already fail-closed [VERIFIED: routes.py:83-112]; any loopback exception must stay 127.0.0.1/localhost-only + `state`-checked (Pitfall 1) |
| Local process races CLI callback port | Spoofing | Bind 127.0.0.1:0 (ephemeral, kernel-chosen); one-shot handler; `state` token rejects forged hits |
| Token leak via world-readable config | Information Disclosure | `os.open(...,0o600)` at creation, atomic `os.replace`; test asserts mode bits (Pitfall 6) |
| Cross-host token replay (self-hosted server impersonating canonical) | Information Disclosure | D-27 per-server tables — token only ever sent to its own `api_url` |
| Batch deletes/reads outside intended tree | Tampering | `--batch` walk confined to the given root, symlinks not followed |
| Poisoned auto-submissions polluting CC0 data | Repudiation/Tampering | D-29: auto mode never invents TMDB identity; entries land `unverified` |
| Slopsquatted new dependency | Tampering | Zero new runtime deps recommended (Standard Stack); tomli-w gated if used |

## Sources

### Primary (HIGH confidence — read/queried this session)
- In-repo source, line-cited throughout: `ovid-client/src/ovid/cli.py`, `client.py`, `submission.py`, `readers/{drive,iso,__init__}.py`, `pyproject.toml`, `tests/{conftest,conftest_bd,test_cli_lookup,test_fixtures}.py`; `api/app/auth/{jwt,deps,config,routes}.py`; `.github/workflows/{ci,release}.yml`; `mkdocs.yml`; `docs/cli-reference.md`; `docker-compose.prod.yml:72`; `.planning/{PROJECT,STATE,REQUIREMENTS,config}.md`; `.planning/research/{STACK,ARCHITECTURE,PITFALLS,SUMMARY}.md` (built on, not duplicated); `.claude/skills/github-actions*/SKILL.md` (React-Native-oriented artifact patterns — not applicable to this Python release flow; repo's own release.yml is the pattern to follow)
- PyPI JSON API: `ovid-client` (ours, 0.2.0, 2026-04-04), `pyinstaller` 6.22.3, `pycdlib` 1.22.0, `tomli-w` 1.2.0, `portalocker` 4.4.2, `udfpy` 404
- GitHub API: `The-Artificer-of-Ciphers-LLC/OVID` release-workflow runs (v0.2.0 run success 2026-04-04T03:25Z); `OxideAV/oxideav-bluray` repo metadata
- gsd-tools seams: `package-legitimacy check` (pyPI verdicts), `classify-confidence` (returned LOW for websearch/webfetch/registry-pypi provider ids — seam tiering ignored in favor of the role's provenance tags; in-repo claims carry Read-file citations instead)

### Secondary (MEDIUM)
- [CITED: github.com/clalancette/pycdlib/issues/19] — maintainer statements on bridge-only UDF and PVD dependency (open, 2019→)
- [CITED: man7.org/linux/man-pages/man8/mkudffs.8.html] — OS UDF support matrix (Linux ≥2.6.26 read 2.50; macOS 10.5+ table claim 2.60; block-size caveats)
- [CITED: freedesktop udisks `udisksctl(1)`; Apple `diskutil(8)`, `drutil(1)` man pages] — command names/verbs
- [CITED: MakeMKV forum thread "UHD discs fail to read on macOS 15.5"; Apple discussions threads] — community evidence for the macOS BD gap (title-level reads; content not fully reviewed)

### Tertiary (LOW)
- macOS universal2-PyInstaller mechanism, udisks property names, /dev group modes, macOS plist keys — tagged `[ASSUMED]` in the Assumptions Log, each with a verification step

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — zero new runtime deps; everything verified in-repo or on PyPI this session
- Architecture: HIGH — composition over existing, line-verified modules; mount seam is the one genuinely new pattern
- Platform behavior (mount/discovery/UDF): MEDIUM — authoritative tables + upstream issues, one live conflict (macOS BD) left as a cheap empirical check
- Pitfalls/release plumbing: HIGH for repo-side facts (workflow read line-by-line, runs verified), MEDIUM for external PyPI settings (config contents not visible from outside)

**Research date:** 2026-11-30
**Valid until:** ~2026-12-30 (stable domain); re-verify the PyPI/trusted-publishing state and macOS mount answer at plan time since both are external state.

