# Phase 05: CLI Scanner Tool - Pattern Map

**Mapped:** 2026-11-30
**Files analyzed:** 21 (10 new source/test, 8 modified, 3 docs)
**Analogs found:** 18 / 21 (3 need RESEARCH.md patterns — mount subprocess seam, login listener, config writer have no codebase precedent)

All analog paths below are git-tracked (verified via `git ls-files`). All target files verified NOT to exist yet (`scan.py`, `mount.py`, `errors.py`, `config.py`, `login.py`, `docs/installation.md` all absent).

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `ovid-client/src/ovid/scan.py` | service (orchestrator) | batch + request-response + file-I/O | `ovid-client/src/ovid/cli.py` (`submit` body l.96-262, `_detect_and_fingerprint` l.298-313) | role-match (composition pipeline) |
| `ovid-client/src/ovid/mount.py` | utility (platform adapter seam) | request-response (subprocess) | `ovid-client/src/ovid/readers/drive.py` (platform-branching delegation) | partial — no subprocess code exists; use RESEARCH.md Pattern 2 |
| `ovid-client/src/ovid/errors.py` | utility (contract module) | — (constants + builders) | `ovid-client/src/ovid/client.py` (`_raise_for_status` l.131-142) | partial — no error module exists |
| `ovid-client/src/ovid/config.py` | store | file-I/O + transform | `ovid-client/src/ovid/client.py` (`__init__` precedence l.17-27) | partial — no config layer exists |
| `ovid-client/src/ovid/login.py` | service | request-response (one-shot HTTP listener) | — none | **no analog** — use RESEARCH.md login-listener example |
| `ovid-client/src/ovid/cli.py` (MODIFY) | controller (CLI) | request-response | itself (`fingerprint` l.25-44, `lookup` l.47-66, `submit` l.69-262) | exact (self-extension) |
| `ovid-client/src/ovid/client.py` (MODIFY) | service (HTTP wrapper) | request-response | itself (`lookup`/`submit` l.33-69) | exact (self-extension) |
| `ovid-client/pyproject.toml` (MODIFY) | config | — | itself (l.5-29, 48-49) | exact |
| `.github/workflows/release.yml` (MODIFY) | config (CI) | batch | itself (trigger l.3-6, jobs) | exact |
| `mkdocs.yml` (MODIFY) | config | — | itself (nav l.31-47) | exact |
| `api/app/auth/routes.py` (MODIFY) | controller (API) | request-response | itself (`_validate_web_redirect_uri` l.83-112) | exact |
| `ovid-client/tests/test_cli_scan.py` | test | request-response/batch | `ovid-client/tests/test_cli_submit.py` + `test_cli_lookup.py` | exact |
| `ovid-client/tests/test_cli_login.py` | test | request-response | `ovid-client/tests/test_cli_lookup.py` | role-match |
| `ovid-client/tests/test_config.py` | test | file-I/O | `ovid-client/tests/test_cli_lookup.py` (pytest structure) | role-match |
| `ovid-client/tests/test_mount.py` | test | request-response (stubbed subprocess) | `test_cli_lookup.py` patch pattern | role-match (no subprocess fixtures exist) |
| `ovid-client/tests/test_errors.py` | test | — (contract table) | `test_cli_lookup.py` (structure only) | role-match |
| `ovid-client/tests/conftest.py` (MODIFY) | test (fixture) | file-I/O | itself (`make_vmg_ifo` l.32, `make_vts_ifo` l.61) | exact |
| `api/tests/test_auth_github.py` (MODIFY or new sibling) | test | request-response | itself (`invalid_redirect_uri` assertions l.331-355) | exact |
| `docs/installation.md` (NEW) | docs | — | `docs/self-hosting.md` (manual-mount conventions, D-07 mirror) | role-match |
| `docs/cli-reference.md` (MODIFY) | docs | — | itself (command-section format l.12-147) | exact |
| `ovid-client/README.md` (MODIFY) | docs | — | itself (CLI Quickstart l.15-42) | exact |

## Pattern Assignments

### `ovid-client/src/ovid/scan.py` (service, batch + request-response)

**Analog:** `ovid-client/src/ovid/cli.py` — the `submit` command body (l.96-262) IS the pipeline `scan` composes; extract, don't rewrite.

**Pipeline reuse pattern** (cli.py l.298-320) — scan must call these, never re-detect:
```python
def _detect_and_fingerprint(path: str) -> dict:
    disc = _open_disc(path)
    return to_fingerprint_json(
        normalize_disc_structure(disc),
        _disc_identity_set(disc),
    )

def _disc_identity_set(disc: Any) -> DiscIdentitySet | None:
    identity_set = getattr(disc, "_identity_set", None)
    if isinstance(identity_set, DiscIdentitySet):
        return identity_set
    return None
```

**Payload-build pattern** (cli.py l.234-249) — auto mode uses the same call with EMPTY identity (D-29: no TMDB guess):
```python
    identity_set = _disc_identity_set(disc)
    payload = build_submit_payload(
        normalize_disc_structure(disc, region_code=region),
        ContributorMetadata(
            title=title, year=year_int, tmdb_id=tmdb_id, imdb_id=imdb_id,
            edition_name=edition_name or None,
            disc_number=disc_number, total_discs=total_discs,
        ),
        identity_set,
    )
```
For auto mode: `ContributorMetadata(title="", year=None, tmdb_id=None, imdb_id="", edition_name=None, disc_number=1, total_discs=1)` — CLI-04 data (`disc_label`/`region_code`) rides through `build_submit_payload` automatically (submission.py l.62-67).

**Wizard extraction target** (cli.py l.120-262): the sequence `_tmdb_search_flow(console, search_movies)` → `Prompt.ask` edition → `IntPrompt.ask` disc#/total → set-membership block (`client.search_sets` / `client.create_set`, l.150-224) → payload build → `client.submit`. Refactor into `run_wizard(console, client, disc, region) -> payload` called by both `submit` and `scan --wizard`.

**Known-disc render** — copy from `_render_lookup` (cli.py l.392-417), the entry card for D-36:
```python
    console.print(f"\n[bold]{title}{year_str}[/bold]")
    console.print(
        f"  Edition: {edition}  ·  Disc {disc_num}/{total_discs}  ·  "
        f"Format: {disc_format}  ·  Confidence: {confidence}"
    )
    console.print(f"  Fingerprint: {data.get('fingerprint', '?')}\n")
```

**Raw-device detection before mount** (readers/__init__.py l.88-94 — the only new branch is "block device → mount first, then re-enter with mount point"):
```python
    try:
        st = os.stat(path)
        if stat.S_ISBLK(st.st_mode):
            return DriveReader(path)
    except OSError:
        pass
```

**Batch skeleton / 429 backoff / walk:** no codebase analog — use RESEARCH.md "Batch skeleton" (D-31-D-35) and `_post_with_retry`; wrap per-file work in one try/except (Pitfall 7: `OVIDClient._raise_for_status` raises `click.ClickException`, cli.py-uncaught it aborts the batch).

---

### `ovid-client/src/ovid/mount.py` (utility, subprocess seam)

**Analog (partial):** `ovid-client/src/ovid/readers/drive.py` — the only existing platform-branching module; copy its delegation/branch shape:
```python
# drive.py l.43-57 — platform branch + wrapped failure with actionable hint
        if stat.S_ISBLK(st.st_mode):
            if sys.platform == "darwin":
                import logging
                logging.getLogger("ovid.readers.drive").info(
                    "Opening macOS block device %s — the disc must be unmounted "
                    "(diskutil unmountDisk) or exported as ISO for raw access.", path)
            try:
                self._delegate = ISOReader(path)
            except (ValueError, PermissionError) as exc:
                raise PermissionError(
                    f"Cannot open block device {path!r}. "
                    f"Try: sudo or unmount the disc first. Detail: {exc}") from exc
```
The macOS unmount hint is already documented there (drive.py l.22-24) — mount.py's macOS error text should match this framing.

**Core pattern:** no subprocess code exists anywhere in `ovid-client/src/` — the three-function seam (`discover_drive`/`mount`/`unmount`) comes from RESEARCH.md Pattern 2 + the mount-helper code example (udisksctl/diskutil, `subprocess.run([...], capture_output=True, text=True, timeout=...)`, list args ONLY, never `shell=True`). Each returns structured results so `errors.py` can map to exit classes.

---

### `ovid-client/src/ovid/errors.py` (utility, published contract)

**Analog (partial):** `client.py` `_raise_for_status` (l.131-142) — the current error-mapping convention:
```python
    @staticmethod
    def _raise_for_status(resp: requests.Response, action: str) -> None:
        """Raise a ``click.ClickException`` with status code and message."""
        try:
            body = resp.json()
            detail = body.get("message") or body.get("error") or resp.text
        except (ValueError, KeyError):
            detail = resp.text
        raise click.ClickException(f"API {action} failed ({resp.status_code}): {detail}")
```
**Existing exit behavior to preserve:** `fingerprint` uses blanket `click.echo(f"Error: {exc}", err=True); sys.exit(1)` (cli.py l.37-39) — frozen for back-compat (RESEARCH A7); only `scan` adopts the new table. JSON envelope must stay consistent with `fingerprint --json`'s bare-dict success shape (cli.py l.41-42). Table-test per RESEARCH Pattern 3 (`EXIT_NO_DISC = 10`, … `EXIT_BATCH_HAD_FAILURES = 20`, pending-login = exit 0).

---

### `ovid-client/src/ovid/config.py` (store, file-I/O)

**Analog (partial):** `client.py.__init__` (l.17-27) — the precedence logic config.py must absorb and extend (flags > env > file > canonical default, D-14/D-19):
```python
        self.base_url = (
            base_url
            or os.environ.get("OVID_API_URL", "http://localhost:8000")
        ).rstrip("/")
        self.token = token or os.environ.get("OVID_TOKEN")
```
The `"http://localhost:8000"` default becomes the config layer's last resort behind `https://oviddb.org` (D-19 — see Pitfall 8: `tests/test_cli_lookup.py:89` asserts exact constructor kwargs; E2E tests rely on `OVID_API_URL`).

**Core pattern:** no TOML/config handling exists in the client — `tomllib` read + hand-rolled writer, per-server `[servers."<url>"]` tables (D-27), `os.open(..., 0o600)` at creation + `os.replace` + `fcntl.flock` sidecar (D-17/D-28, Pitfall 6) all come from RESEARCH.md config example. Import must stay Windows-safe (D-23: guard `fcntl` import).

---

### `ovid-client/src/ovid/login.py` (service, request-response)

**No analog.** No HTTP-listener, `webbrowser`, or `secrets` usage anywhere in `ovid-client/src/`. Use RESEARCH.md "Login: one-shot localhost OAuth listener" code example verbatim as the starting shape (stdlib `http.server` on `127.0.0.1:0`, `secrets.token_urlsafe(24)` state param, always print URL + port, D-26).

**Server-side contract it plugs into** — `api/app/auth/routes.py` `finalize_auth` (l.204-209) appends the JWT and 302s back:
```python
    web_redirect_uri = request.session.pop("web_redirect_uri", "")
    if web_redirect_uri:
        from starlette.responses import RedirectResponse
        separator = "&" if "?" in web_redirect_uri else "?"
        redirect_url = f"{web_redirect_uri}{separator}{urlencode({'token': jwt_token})}"
        return RedirectResponse(url=redirect_url, status_code=302)
```
and each provider login route takes it as a query param (routes.py l.225-232):
```python
@auth_router.get("/github/login")
async def github_login(request: Request, web_redirect_uri: str = "", pending_link_id: str = ""):
    ...
    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri
```
`whoami` data source: `GET /v1/auth/me` (routes.py l.316-329).

---

### `ovid-client/src/ovid/cli.py` (MODIFY — controller, request-response)

**Analog:** itself. New commands join the existing group (l.20-22):
```python
@click.group()
def main() -> None:
    """OVID — Open Video Disc Identification Database client."""
```
**Option pattern to copy for `scan`/`login`/`logout`/`whoami`** (l.47-51, 69-78):
```python
@main.command()
@click.argument("path")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
@click.option("--json", "-j", "output_json", is_flag=True, default=False, ...)
```
Note the local-import convention inside commands (`from ovid.client import OVIDClient` at call time, l.57, 87-91) — it is what makes `patch("ovid.client.OVIDClient")` work in tests; keep it for scan/login commands. Rich imports are also function-local (`from rich.console import Console`, l.87-88).

**`--json` output convention** (l.41-44): `click.echo(json.dumps(result, indent=2))` on the flag, plain otherwise.

---

### `ovid-client/src/ovid/client.py` (MODIFY — service, request-response)

**Analog:** itself. New methods follow `lookup` (l.33-47): build URL from `self.base_url`, `self._session.<verb>`, status-code branch, `self._raise_for_status(resp, "<action>")` fallthrough. Bearer header pattern for writes (l.59-64):
```python
        headers: dict[str, str] = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        resp = self._session.post(url, json=payload, headers=headers)
```
Add: `me()` (GET /v1/auth/me), 429 `Retry-After` handling per D-33 (single `_post_with_retry` path — RESEARCH "Don't Hand-Roll" table), and consume the resolved default URL from `config.py` instead of hard-coded `localhost:8000` (l.24).

---

### `ovid-client/pyproject.toml` (MODIFY — config)

Exact edits (D-40/D-44): `version = "0.2.0"` → `"0.3.0"` (l.7); `requires-python = ">=3.9"` → `">=3.11"` (l.11); drop `3.9`/`3.10` classifiers, keep through `3.12` (l.23-26 — CI pins 3.12, don't claim untested versions). Entry point `ovid = "ovid.cli:main"` (l.48-49) unchanged — new commands ride it.

---

### `.github/workflows/release.yml` (MODIFY — CI config)

**Analog:** itself. Key constraints and anchors:
- Trigger (l.3-6) currently `tags: ["v*"]` — must ADD `ovid-client-v*`; do NOT create a new workflow file (PyPI trusted publishing is filename-bound to `release.yml`, R-04).
- Gate `docker`/`docker-web`/`release` on `github.ref_name` prefix so client-only tags skip them (jobs at l.69, l.107, l.212).
- `pypi` job (l.43-67) is the working trusted-publishing path (`id-token: write`, `pypa/gh-action-pypi-publish@release/v1`, `packages-dir: ovid-client/dist/`) — extend with a `twine check` step, don't rewrite.
- `cli-binaries` matrix (l.145-210): add tar.gz wrap step (`tar czf ovid-<os>-<arch>.tar.gz ovid`) after the existing smoke test (l.202-204: `./ovid-client/dist/${{ matrix.artifact }} fingerprint --help` — extend with `scan --help`); extend hidden-imports (l.185-199) with `ovid.scan`, `ovid.mount`, `ovid.config`, `ovid.login`, `ovid.errors`.
- Release-asset assembly (l.230-238) + `gh release create ... --prerelease` (l.249-258) — per-file cp lines become tarballs; `--prerelease` decision per Open Question 5; add the D-39 `xattr -d com.apple.quarantine` line to the notes fallback (l.244-247).

---

### `mkdocs.yml` (MODIFY — config)

Register the new page under User Guide (l.36-38):
```yaml
  - User Guide:
    - CLI Reference: cli-reference.md
    - Installation: installation.md     # NEW (D-45)
    - Self-Hosting Guide: self-hosting.md
```
CI gate: `mkdocs build --strict` (ci.yml `docs-build` job) fails on nav entries pointing at missing files — docs file and nav entry must land in the same plan.

---

### `api/app/auth/routes.py` (MODIFY — controller, request-response)

**Analog:** itself, `_validate_web_redirect_uri` (l.83-112). The loopback rule inserts beside the CORS-derived host check while keeping fail-closed semantics:
```python
    allowed_hosts = {
        urlparse(origin.strip()).netloc
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip() and origin.strip() != "*"
    }
    if parsed.netloc not in allowed_hosts:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_redirect_uri", "reason": "Host not allowed"},
        )
```
Add a *separate* rule accepting `parsed.hostname in ("127.0.0.1", "localhost")` (any port) — Pitfall 1's security-reviewed exception. Error shape convention on rejection: `detail={"error": ..., "reason": ...}` (used at l.98-101, 109-112, 156).

**API test analog:** `api/tests/test_auth_github.py` l.331-355 — existing rejection assertions to mirror for the accept case:
```python
        assert resp.json()["detail"]["error"] == "invalid_redirect_uri"
```

---

### `ovid-client/tests/test_cli_scan.py` (test)

**Analogs:** `test_cli_lookup.py` + `test_cli_submit.py`.

**Client-patch convention** (test_cli_lookup.py l.11-14, 50-56) — local imports in cli.py are why this path works:
```python
# OVIDClient is imported locally inside the lookup command as
# ``from ovid.client import OVIDClient``, so we patch it at the
# canonical module path.
PATCH_CLIENT = "ovid.client.OVIDClient"

class TestLookupCommand:
    @patch(PATCH_CLIENT)
    def test_found(self, MockClient: MagicMock) -> None:
        instance = MockClient.return_value
        instance.lookup.return_value = SAMPLE_LOOKUP
        runner = CliRunner()
        result = runner.invoke(main, ["lookup", "sha256:deadbeef"])
        assert result.exit_code == 0
```

**Wizard-with-input convention** (test_cli_submit.py l.68-97) — for `scan --wizard`:
```python
    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_full_wizard(self, mock_from_path, mock_search, mock_get_movie, mock_client_cls, monkeypatch):
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()
        ...
        result = runner.invoke(main, ["submit", "/dev/dvd", "--token", "tok123"],
                               input="The Matrix\n1\n\n1\n1\nN\n")
        assert result.exit_code == 0, result.output
        payload = mock_client.submit.call_args[0][0]
```
Also reuse `_make_disc()` (test_cli_submit.py l.19-47) mock-Disc builder, and pin client construction (`mock_client_cls.assert_called_once_with(...)`, l.134) — note Pitfall 8: that assertion at test_cli_lookup.py:89 / test_cli_submit.py:134 must be updated when default-URL precedence moves into config.py.

Mount-seam tests (`patch("ovid.mount.discover_drive", ...)`) and `make_test_iso()` come from RESEARCH.md (Validation Architecture CLI-01b; pycdlib writes what it can read).

---

### `ovid-client/tests/conftest.py` (MODIFY — fixture)

**Analog:** itself — `make_vmg_ifo(vts_count, title_entries)` (l.32) and `make_vts_ifo(...)` (l.61) produce the synthetic IFO blobs; the new `make_test_iso()` masters those blobs into a VIDEO_TS layout via pycdlib (bridge format), per RESEARCH Wave 0.

---

### `docs/installation.md` (NEW — docs)

**Analog:** `docs/self-hosting.md` (headless manual-mount conventions to mirror per D-07) and `docs/docker-quickstart.md` (tabbed per-platform install blocks). mkdocs-material extensions available: `admonition`, `pymdownx.tabbed` (mkdocs.yml l.49-55) — use tabbed blocks for Homebrew/apt/dnf matrix (D-45).

### `docs/cli-reference.md` (MODIFY — docs)

Per-command template already established (l.12-54): heading → syntax → Arguments table → Options table → Output → Examples → **Exit codes table**. Add `scan`/`login`/`logout`/`whoami` sections; extend the Environment Variables table (l.152-158) with the D-14 precedence note and the new default `https://oviddb.org` (currently lists `http://localhost:8000` at l.75/117/156 — update with the D-19 change, Pitfall 8).

### `ovid-client/README.md` (MODIFY — docs)

Keep the "30-second" PyPI-rendered path (l.7-42): `pip install ovid-client` + `ovid scan /dev/sr0` as the first example (D-45); update "Requires Python 3.9+" (l.13) to 3.11+.

## Shared Patterns

### Click command + local-import + option conventions
**Source:** `ovid-client/src/ovid/cli.py` l.20-95
**Apply to:** `scan`, `login`, `logout`, `whoami` commands and everything in `scan.py`/`login.py` they call.
Import heavy collaborators (`OVIDClient`, rich, tmdb) *inside* the command function — existing tests patch `ovid.client.OVIDClient` at the canonical path because of it.

### Error surfacing to the terminal
**Source:** `cli.py` l.37-39 (fingerprint: `click.echo(f"Error: {exc}", err=True); sys.exit(1)`) and `client.py` l.131-142 (`click.ClickException` with `f"API {action} failed ({status}): {detail}"`).
**Apply to:** all new commands route failures through `errors.py` classes/envelope instead of ad-hoc echoes; `fingerprint`'s exit-1 stays untouched (A7).

### Rich rendering conventions
**Source:** `cli.py` `_render_lookup` (l.392-467) and `submit` step prints (l.106-118, 254-257) — `Console()`, `[bold]`/`[green]✓[/green]`/`[yellow]`/`[dim]` markup, `Table` with `#`/`Title`/… columns, `·`-separated metadata lines.
**Apply to:** scan entry card (D-36), stage progress (D-13), login prints (D-26).

### Precedence resolution (flags > env > file > default)
**Source:** `client.py` l.17-27 (current flags>env).
**Apply to:** `config.py::resolve_credentials` (single implementation, D-14); `OVIDClient.__init__` and all commands consume the resolved value (Pitfall 8).

### Test harness
**Source:** `test_cli_lookup.py` l.1-14 + `test_cli_submit.py` l.1-47 — `from unittest.mock import MagicMock, patch`, `CliRunner().invoke(main, [...], input=...)`, `@patch("ovid.client.OVIDClient")`, payload assertions via `call_args[0][0]`.
**Apply to:** all five new test files; new seams (`ovid.mount.*`) are monkeypatched the same way.

### No shell interpolation, ever
**Source:** none in codebase (all new). RESEARCH anti-pattern list + `subprocess.run([...])` list-args only — device paths/labels are attacker-influenced (Security Domain threat table).

## No Analog Found

| File | Role | Data Flow | Reason / Substitute |
|------|------|-----------|---------------------|
| `ovid-client/src/ovid/login.py` | service | request-response (one-shot listener) | No HTTP server / `webbrowser` / OAuth code in the client; use RESEARCH.md login-listener example + `finalize_auth` contract (routes.py l.204-209) |
| `ovid-client/src/ovid/config.py` | store | file-I/O | No TOML or config-file handling anywhere in the client; use RESEARCH.md config example (tomllib read + hand-rolled writer + fcntl lock) |
| `ovid-client/src/ovid/mount.py` (subprocess mechanics) | utility | request-response (subprocess) | No `subprocess` usage in `ovid-client/src/`; drive.py only supplies the platform-branch/error-hint framing — core from RESEARCH.md Pattern 2 |

## Metadata

**Analog search scope:** `ovid-client/src/ovid/` (all modules), `ovid-client/tests/`, `api/app/auth/`, `api/tests/`, `.github/workflows/`, `docs/`, `mkdocs.yml`, root configs
**Files scanned:** ~30; read in full: 12 (cli.py, client.py, submission.py, readers/{__init__,drive,iso}.py, test_cli_lookup.py, test_cli_submit.py (partial), pyproject.toml, release.yml, mkdocs.yml, cli-reference.md, README.md) + targeted reads of api/app/auth/routes.py
**Tracked-source check:** all analog paths verified git-tracked via `git ls-files`; no gitignored mirrors used
**Pattern extraction date:** 2026-11-30
