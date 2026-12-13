"""End-to-end bootstrap tests — snapshot dump -> verified mirror import (SYNC-03).

Wave 0 tests for plan 04-01 (tracer).  The canonical side is a file-based
SQLite database in tmp_path seeded directly, dumped with the relocated
``api/scripts/dump_cc0.py``.  The mirror side is the conftest in-memory
``db_session``.  HTTP is doubled with the established
``MagicMock(spec=httpx.Client)`` pattern: ``get`` serves the snapshot
metadata read back from the canonical ``sync_state`` rows, ``stream``
yields the produced .gz bytes.
"""

import gzip
import hashlib
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Make api/scripts/ importable (same pattern as test_sync_daemon.py)
_scripts_dir = str(Path(__file__).parent.parent / "scripts")
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

import dump_cc0  # noqa: E402
import sync as sync_daemon  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402
    Disc,
    DiscChapter,
    DiscRelease,
    DiscSet,
    DiscTitle,
    DiscTrack,
    GlobalSeq,
    Release,
    SyncState,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolate_bootstrap_tmp(tmp_path, monkeypatch):
    """Keep the persistent bootstrap temp dir (D-12 resume path) per-test —
    otherwise a leftover partial in the system temp would leak between tests."""
    monkeypatch.setattr(sync_daemon.tempfile, "gettempdir", lambda: str(tmp_path))


def _seed_canonical_db(path: Path) -> tuple[str, dict]:
    """Create a file-based SQLite canonical DB with one set-member disc.

    Seeds: GlobalSeq(seq=7), one release, one disc_set, one disc in the set
    with one title, one audio track, and two chapters.  Returns
    ``(database_url, ids)``.
    """
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    db.add(GlobalSeq(id=1, current_seq=7))

    release = Release(
        title="Bootstrap Film",
        year=2024,
        content_type="movie",
        tmdb_id=4242,
    )
    db.add(release)
    db.flush()

    disc_set = DiscSet(
        release_id=release.id,
        edition_name="Collector's Set",
        total_discs=3,
    )
    db.add(disc_set)
    db.flush()

    disc = Disc(
        fingerprint="dvd-BOOTSTRAP-001",
        format="DVD",
        status="verified",
        seq_num=7,
        disc_set_id=disc_set.id,
        disc_number=1,
        total_discs=3,
    )
    db.add(disc)
    db.flush()

    db.execute(
        DiscRelease.__table__.insert().values(
            disc_id=disc.id, release_id=release.id
        )
    )

    title = DiscTitle(
        disc_id=disc.id,
        title_index=1,
        title_type="main_feature",
        duration_secs=6000,
        chapter_count=2,
        is_main_feature=True,
        display_name="Main Feature",
    )
    db.add(title)
    db.flush()

    db.add(
        DiscTrack(
            disc_title_id=title.id,
            track_type="audio",
            track_index=0,
            language_code="en",
            codec="ac3",
            channels=6,
            is_default=True,
        )
    )
    db.add(
        DiscChapter(
            disc_title_id=title.id, chapter_index=1, name="Opening", start_time_secs=0
        )
    )
    db.add(
        DiscChapter(
            disc_title_id=title.id, chapter_index=2, name=None, start_time_secs=300
        )
    )

    db.commit()
    ids = {
        "release_id": str(release.id),
        "set_id": str(disc_set.id),
        "disc_id": str(disc.id),
    }
    db.close()
    return url, ids


def _read_sync_state(database_url: str) -> dict[str, str]:
    """Read all sync_state rows back from the canonical DB as a dict."""
    engine = create_engine(database_url)
    db = sessionmaker(bind=engine)()
    try:
        return {row.key: row.value for row in db.query(SyncState).all()}
    finally:
        db.close()


def _snapshot_meta(state: dict[str, str]) -> dict:
    """Map sync_state rows to the /v1/sync/snapshot response shape."""
    return {
        "snapshot_seq": int(state["snapshot_seq"]),
        "url": state["snapshot_url"],
        "size_bytes": int(state["snapshot_size_bytes"]),
        "record_count": int(state["snapshot_record_count"]),
        "sha256": state["snapshot_sha256"],
        "generated_at": state.get("snapshot_generated_at"),
    }


def _mock_response(json_data, status_code=200):
    """Build a mock httpx.Response (pattern from test_sync_daemon.py)."""
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.raise_for_status = MagicMock()
    return resp


def _mock_bootstrap_client(meta: dict, gz_bytes: bytes) -> MagicMock:
    """Client double: snapshot GET serves *meta*; stream yields *gz_bytes*."""
    client = MagicMock(spec=httpx.Client)
    client.get.return_value = _mock_response(meta)

    stream_resp = MagicMock()
    stream_resp.raise_for_status = MagicMock()
    chunks = [gz_bytes[i : i + 4096] for i in range(0, len(gz_bytes), 4096)] or [b""]
    stream_resp.iter_raw.return_value = chunks

    stream_cm = MagicMock()
    stream_cm.__enter__.return_value = stream_resp
    stream_cm.__exit__.return_value = False
    client.stream.return_value = stream_cm
    return client


def _rewrite_snapshot(src: Path, lines: list[str]) -> bytes:
    """Re-gzip *lines* into a new snapshot file at *src*; return its bytes."""
    payload = "".join(line if line.endswith("\n") else line + "\n" for line in lines)
    gz_bytes = gzip.compress(payload.encode("utf-8"))
    src.write_bytes(gz_bytes)
    return gz_bytes


# ---------------------------------------------------------------------------
# Happy path: dump -> gates 1-3 -> mirror rows + last_synced_seq
# ---------------------------------------------------------------------------

class TestBootstrap:
    def test_bootstrap_happy_path(self, tmp_path, db_session):
        """Full tracer path: dump produces gz+sidecar+keys; bootstrap imports
        in one transaction, passes all three gates, sets last_seq."""
        canon_url, ids = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        dump_cc0.dump_discs(canon_url, str(gz_path))

        # --- Snapshot contract (SYNC-01) ---------------------------------
        # Pitfall 1 guard: the stored digest is over the COMPRESSED file —
        # re-hash the produced file and compare to sidecar and sync_state.
        gz_bytes = gz_path.read_bytes()
        digest = hashlib.sha256(gz_bytes).hexdigest()
        state = _read_sync_state(canon_url)
        assert state["snapshot_sha256"] == digest
        sidecar = Path(str(gz_path) + ".sha256")
        assert sidecar.read_text() == f"{digest}  {gz_path.name}\n"

        # D-07 URL layout, never file:// (Pitfall 10)
        assert state["snapshot_url"].startswith("https://snapshots.oviddb.org/")
        assert state["snapshot_url"].endswith(f"/{gz_path.name}")
        assert state["snapshot_url"].count("/") >= 4

        # Header line first (D-01/D-21)
        with gzip.open(gz_path, "rt", encoding="utf-8") as gz:
            header_line = gz.readline()
            disc_line = gz.readline()
        header = json.loads(header_line)
        assert header["type"] == "snapshot_header"
        assert header["protocol_version"] == 1
        assert header["snapshot_seq"] == 7
        assert header["record_count"] == 1
        datetime.fromisoformat(header["generated_at"])

        # Feed/snapshot shape parity incl. nested disc_set (owner decision 1)
        disc_rec = json.loads(disc_line)
        assert disc_rec["type"] == "disc"
        assert disc_rec["disc_set"]["id"] == ids["set_id"]
        assert disc_rec["disc_set"]["edition_name"] == "Collector's Set"
        assert disc_rec["disc_set"]["total_discs"] == 3

        # --- Bootstrap (SYNC-03, gates 1-3) ------------------------------
        meta = _snapshot_meta(state)
        client = _mock_bootstrap_client(meta, gz_bytes)

        imported = sync_daemon.bootstrap("http://canonical.test", db_session, client=client)
        assert imported == 1

        # Mirror rows match the canonical disc
        disc = db_session.query(Disc).one()
        assert disc.fingerprint == "dvd-BOOTSTRAP-001"
        assert disc.status == "verified"
        assert disc.seq_num == 7

        titles = db_session.query(DiscTitle).all()
        assert len(titles) == 1
        assert titles[0].title_index == 1
        assert titles[0].display_name == "Main Feature"

        assert db_session.query(DiscTrack).count() == 1

        chapters = db_session.query(DiscChapter).order_by(DiscChapter.chapter_index).all()
        assert [(c.chapter_index, c.name, c.start_time_secs) for c in chapters] == [
            (1, "Opening", 0),
            (2, None, 300),
        ]

        # Release linked
        assert [r.title for r in disc.releases] == ["Bootstrap Film"]

        # disc_set membership applied by canonical UUID (Pitfall 2)
        mirror_set = db_session.query(DiscSet).one()
        assert str(mirror_set.id) == ids["set_id"]
        assert mirror_set.edition_name == "Collector's Set"
        assert mirror_set.total_discs == 3
        assert str(disc.disc_set_id) == ids["set_id"]

        # Gate 3: last_synced_seq == header snapshot_seq
        assert sync_daemon.get_last_seq(db_session) == 7

    def test_bootstrap_refuses_nonempty_db(self, db_session):
        """D-11: any existing disc rows -> non-zero exit, no HTTP, no writes."""
        db_session.add(
            Disc(fingerprint="existing-disc", format="DVD", status="unverified")
        )
        db_session.commit()

        client = MagicMock(spec=httpx.Client)
        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        client.get.assert_not_called()
        # Untouched
        assert db_session.query(Disc).count() == 1
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_bootstrap_gate1_hash_mismatch(self, tmp_path, db_session):
        """Gate 1 (D-08/D-13): one corrupted byte -> abort non-zero, DB empty."""
        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))

        meta = _snapshot_meta(_read_sync_state(canon_url))

        corrupt = bytearray(gz_path.read_bytes())
        corrupt[-1] ^= 0xFF  # flip a byte — gate 1 fires before any import
        client = _mock_bootstrap_client(meta, bytes(corrupt))

        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        assert db_session.query(Disc).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_bootstrap_gate2_title_chapter_mismatch(self, tmp_path, db_session):
        """Gate 2 covers titles AND chapters (D-13 / Pattern 3 step 7).

        A snapshot whose header count says one disc but whose body repeats
        the same disc line yields disc-count agreement yet title/chapter
        sums (2/4) that diverge from the upserted rows (1/2) — gate 2 must
        fail on the nested-array comparison and roll back to empty (D-12).
        """
        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))

        meta = _snapshot_meta(_read_sync_state(canon_url))

        with gzip.open(gz_path, "rt", encoding="utf-8") as gz:
            lines = gz.readlines()
        # header + disc line duplicated (same fingerprint -> upsert collapses
        # titles/chapters, so DB rows < streamed sums)
        gz_bytes = _rewrite_snapshot(gz_path, [lines[0], lines[1], lines[1]])
        meta["sha256"] = hashlib.sha256(gz_bytes).hexdigest()  # gate 1 passes

        client = _mock_bootstrap_client(meta, gz_bytes)
        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        # Rolled back to empty (D-12)
        assert db_session.query(Disc).count() == 0
        assert db_session.query(DiscTitle).count() == 0
        assert db_session.query(DiscChapter).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_bootstrap_refuses_unsupported_protocol_version(self, tmp_path, db_session):
        """D-21: header protocol_version != 1 -> clear refusal, DB untouched."""
        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))

        meta = _snapshot_meta(_read_sync_state(canon_url))

        with gzip.open(gz_path, "rt", encoding="utf-8") as gz:
            lines = gz.readlines()
        header = json.loads(lines[0])
        header["protocol_version"] = 99
        gz_bytes = _rewrite_snapshot(gz_path, [json.dumps(header), *lines[1:]])
        meta["sha256"] = hashlib.sha256(gz_bytes).hexdigest()

        client = _mock_bootstrap_client(meta, gz_bytes)
        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        assert db_session.query(Disc).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_bootstrap_rejects_non_http_url_scheme(self, tmp_path, db_session):
        """T-04-02: a url field with a non-http(s) scheme is refused before
        any download."""
        client = MagicMock(spec=httpx.Client)
        client.get.return_value = _mock_response(
            {
                "snapshot_seq": 1,
                "url": "file:///etc/passwd",
                "size_bytes": 1,
                "record_count": 0,
                "sha256": "x",
            }
        )

        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        client.stream.assert_not_called()


# ---------------------------------------------------------------------------
# Resumable Range download tests (D-12 / T-04-13) — httpx.MockTransport is
# the sanctioned double for the download stage (RESEARCH "Don't Hand-Roll").
# ---------------------------------------------------------------------------

class TestResumeDownload:
    def test_resume_206_appends(self, tmp_path, db_session):
        """A pre-existing 1000-byte partial resumes via Range/206 (append)."""
        full = bytes(range(256)) * 8  # 2048 bytes
        assert len(full) == 2048
        part, rest = full[:1000], full[1000:]
        dest = tmp_path / "snapshot.ndjson.gz"
        dest.write_bytes(part)

        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "HEAD":
                return httpx.Response(
                    200, headers={"Accept-Ranges": "bytes", "ETag": '"v1"'}
                )
            seen["range"] = request.headers.get("Range")
            if seen["range"] == "bytes=1000-":
                return httpx.Response(206, stream=httpx.ByteStream(rest), headers={"ETag": '"v1"'})
            return httpx.Response(200, stream=httpx.ByteStream(full), headers={"ETag": '"v1"'})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        sync_daemon.download_snapshot(
            client, "https://snapshots.test/snap.gz", str(dest), db_session
        )

        assert seen["range"] == "bytes=1000-"
        assert dest.read_bytes() == full  # appended, not truncated/re-fetched

        # The ETag is cached in sync_state so a later resume can send If-Range.
        row = db_session.query(SyncState).filter_by(key="snapshot_dl_validator").first()
        assert row is not None and row.value == '"v1"'

    def test_resume_200_with_offset_restarts(self, tmp_path, db_session):
        """A 200 despite the Range header (server ignored it) restarts at zero.

        The fails_when gate: appending instead of restarting shows up HERE as
        a byte-length mismatch (junk prefix + full body), not a hang.
        """
        full = gzip.compress(b"snapshot payload " * 200)
        dest = tmp_path / "snapshot.ndjson.gz"
        dest.write_bytes(b"X" * 1000)  # stale partial

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "HEAD":
                return httpx.Response(200, headers={"Accept-Ranges": "bytes"})
            # Server ignores Range -> 200 with the whole file.
            # stream=ByteStream keeps the response unread so iter_raw() works.
            return httpx.Response(200, stream=httpx.ByteStream(full))

        client = httpx.Client(transport=httpx.MockTransport(handler))
        sync_daemon.download_snapshot(
            client, "https://snapshots.test/snap.gz", str(dest), db_session
        )

        data = dest.read_bytes()
        assert len(data) == len(full)  # no junk prefix — truncated and restarted
        assert data == full

    def test_if_range_changed_restarts(self, tmp_path, db_session):
        """Stored ETag no longer matches: server answers the If-Range with a
        200 (file replaced mid-download, T-04-13) -> start over, never stitch."""
        full = gzip.compress(b"second generation snapshot")
        dest = tmp_path / "snapshot.ndjson.gz"
        dest.write_bytes(b"old-generation partial bytes" * 40)
        db_session.add(SyncState(key="snapshot_dl_validator", value='"etag-gen-1"'))
        db_session.commit()

        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "HEAD":
                return httpx.Response(200, headers={"Accept-Ranges": "bytes"})
            seen["if_range"] = request.headers.get("If-Range")
            # Validator mismatch => RFC says serve 200 with the full new file.
            return httpx.Response(200, stream=httpx.ByteStream(full), headers={"ETag": '"etag-gen-2"'})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        sync_daemon.download_snapshot(
            client, "https://snapshots.test/snap.gz", str(dest), db_session
        )

        assert seen["if_range"] == '"etag-gen-1"'  # stored validator was sent
        assert dest.read_bytes() == full           # restarted from zero
        row = db_session.query(SyncState).filter_by(key="snapshot_dl_validator").first()
        assert row.value == '"etag-gen-2"'         # refreshed for the next resume


# ---------------------------------------------------------------------------
# Staleness refusal tests (D-14) — age is head-timestamp minus generated_at,
# both canonical-server clocks, so local clock skew cannot change the verdict.
# ---------------------------------------------------------------------------

def _fake_get(meta: dict, head_payload: dict):
    """client.get dispatch: snapshot route serves *meta*, head serves *head_payload*."""

    def _get(url, **kwargs):
        if url.endswith("/v1/sync/snapshot"):
            return _mock_response(meta)
        return _mock_response(head_payload)

    return _get


class TestStalenessGate:
    def test_stale_snapshot_refused(self, db_session, caplog):
        """generated_at 15 days before the head timestamp -> refuse before
        downloading, with a log line naming the age; no import, no last_seq."""
        gen = datetime.now(timezone.utc) - timedelta(days=15)
        head_ts = datetime.now(timezone.utc).isoformat()
        meta = {
            "snapshot_seq": 7,
            "url": "https://snapshots.test/snap.gz",
            "size_bytes": 10,
            "record_count": 1,
            "sha256": "x",
            "generated_at": gen.isoformat(),
        }
        client = MagicMock(spec=httpx.Client)
        client.get.side_effect = _fake_get(meta, {"seq": 7, "timestamp": head_ts})

        with caplog.at_level(logging.ERROR, logger="ovid.sync"):
            with pytest.raises(SystemExit) as excinfo:
                sync_daemon.bootstrap("http://canonical.test", db_session, client=client)

        assert excinfo.value.code != 0
        client.stream.assert_not_called()  # refused BEFORE downloading
        assert sync_daemon.get_last_seq(db_session) == 0
        assert any(
            "snapshot_stale" in r.getMessage() and "age_days=15" in r.getMessage()
            for r in caplog.records
        )

    def test_staleness_uses_server_clocks(self, monkeypatch):
        """Monkeypatching the LOCAL clock far into past/future does not change
        the verdict — age = head timestamp - generated_at (server-to-server)."""

        class FrozenDatetime(datetime):
            """datetime.now() is absurd; fromisoformat still parses normally."""

            @classmethod
            def now(cls, tz=None):
                return datetime(1971, 1, 1, tzinfo=timezone.utc)

        gen = datetime(2026, 6, 1, tzinfo=timezone.utc)
        stale_head = (gen + timedelta(days=15)).isoformat()
        fresh_head = (gen + timedelta(days=1)).isoformat()

        monkeypatch.setattr(sync_daemon, "datetime", FrozenDatetime)
        monkeypatch.delenv("SYNC_SNAPSHOT_MAX_AGE_DAYS", raising=False)

        # Local clock ~55 years in the past: still stale (server clocks say 15d).
        stale, age = sync_daemon.check_snapshot_staleness(gen.isoformat(), stale_head)
        assert stale is True and 14.9 < age < 15.1

        # Same frozen clock: NOT stale when server clocks say 1 day.
        stale, age = sync_daemon.check_snapshot_staleness(gen.isoformat(), fresh_head)
        assert stale is False and 0.9 < age < 1.1

    def test_max_age_configurable(self, monkeypatch):
        """SYNC_SNAPSHOT_MAX_AGE_DAYS=1 refuses a 2-day-old snapshot; the
        absent env defaults to 14 days (D-14 default)."""
        gen = datetime(2026, 6, 1, tzinfo=timezone.utc)
        head_ts = (gen + timedelta(days=2)).isoformat()

        monkeypatch.delenv("SYNC_SNAPSHOT_MAX_AGE_DAYS", raising=False)
        stale, _ = sync_daemon.check_snapshot_staleness(gen.isoformat(), head_ts)
        assert stale is False  # default 14 days

        monkeypatch.setenv("SYNC_SNAPSHOT_MAX_AGE_DAYS", "1")
        stale, age = sync_daemon.check_snapshot_staleness(gen.isoformat(), head_ts)
        assert stale is True and 1.9 < age < 2.1


# ---------------------------------------------------------------------------
# Gate 0: Hybrid PQC signature verification tests (ADR-0002)
# ---------------------------------------------------------------------------

def _mock_signed_bootstrap_client(
    meta: dict,
    gz_bytes: bytes,
    sig_envelope: dict | None = None,
    sig_status: int = 200,
    sig_invalid_json: bool = False,
) -> MagicMock:
    client = _mock_bootstrap_client(meta, gz_bytes)

    def _get(url, **kwargs):
        if url.endswith(".sig.json"):
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = sig_status
            if sig_invalid_json:
                resp.json.side_effect = ValueError("bad json")
            else:
                resp.json.return_value = sig_envelope or {}
            resp.raise_for_status = MagicMock()
            return resp
        return _mock_response(meta)

    client.get.side_effect = _get
    return client


class TestGate0SignatureVerification:
    def test_gate0_require_signature_missing_bundle_fails_closed(self, tmp_path, db_session):
        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))

        meta = _snapshot_meta(_read_sync_state(canon_url))
        client = _mock_bootstrap_client(meta, gz_path.read_bytes())

        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap(
                "http://canonical.test",
                db_session,
                client=client,
                pubkey_bundle_path=None,
                require_signature=True,
            )

        assert excinfo.value.code == 1
        assert db_session.query(Disc).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_gate0_404_sig_fails_closed_before_gate1(self, tmp_path, db_session):
        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))

        bundle = tmp_path / "pubkey-bundle.json"
        bundle.write_text('{"version": 1}')

        meta = _snapshot_meta(_read_sync_state(canon_url))
        client = _mock_signed_bootstrap_client(meta, gz_path.read_bytes(), sig_status=404)

        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap(
                "http://canonical.test",
                db_session,
                client=client,
                pubkey_bundle_path=str(bundle),
                require_signature=True,
            )

        assert excinfo.value.code == 1
        assert db_session.query(Disc).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_gate0_tampered_sig_fails_closed(self, tmp_path, db_session, monkeypatch):
        from app.pqc_signing import SignatureVerificationError, generate_hybrid_keypair, sign_file, supports_mldsa87

        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))
        gz_bytes = gz_path.read_bytes()
        meta = _snapshot_meta(_read_sync_state(canon_url))

        if supports_mldsa87():
            keys = generate_hybrid_keypair(tmp_path / "keys", key_id="gate0-test")
            envelope = sign_file(gz_path, keys["mldsa87_private_key"], keys["ed25519_private_key"], key_id="gate0-test")
            envelope["ed25519_sig"] = "AAAA"
            bundle_path = keys["pubkey_bundle"]
        else:
            bundle_file = tmp_path / "pubkey-bundle.json"
            bundle_file.write_text('{"version": 1}')
            bundle_path = str(bundle_file)
            envelope = {"version": 1, "algorithm": "ML-DSA-87+Ed25519", "key_id": "gate0-test"}

            def _fail_verify(*args, **kwargs):
                raise SignatureVerificationError("tampered")

            monkeypatch.setattr(sync_daemon, "verify_file_signature", _fail_verify)

        client = _mock_signed_bootstrap_client(meta, gz_bytes, sig_envelope=envelope)
        with pytest.raises(SystemExit) as excinfo:
            sync_daemon.bootstrap(
                "http://canonical.test",
                db_session,
                client=client,
                pubkey_bundle_path=bundle_path,
                require_signature=True,
            )

        assert excinfo.value.code == 1
        assert db_session.query(Disc).count() == 0
        assert sync_daemon.get_last_seq(db_session) == 0
        assert not (tmp_path / "ovid-bootstrap" / "snapshot.ndjson.gz").exists()

    def test_gate0_pass_imports_snapshot(self, tmp_path, db_session, monkeypatch):
        from app.pqc_signing import generate_hybrid_keypair, sign_file, supports_mldsa87

        canon_url, _ = _seed_canonical_db(tmp_path / "canonical.db")
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"
        dump_cc0.dump_discs(canon_url, str(gz_path))
        gz_bytes = gz_path.read_bytes()
        meta = _snapshot_meta(_read_sync_state(canon_url))

        if supports_mldsa87():
            keys = generate_hybrid_keypair(tmp_path / "keys", key_id="gate0-test")
            envelope = sign_file(gz_path, keys["mldsa87_private_key"], keys["ed25519_private_key"], key_id="gate0-test")
            bundle_path = keys["pubkey_bundle"]
        else:
            bundle_file = tmp_path / "pubkey-bundle.json"
            bundle_file.write_text('{"version": 1}')
            bundle_path = str(bundle_file)
            envelope = {"version": 1, "algorithm": "ML-DSA-87+Ed25519", "key_id": "gate0-test"}
            monkeypatch.setattr(sync_daemon, "verify_file_signature", lambda *a, **kw: envelope)

        client = _mock_signed_bootstrap_client(meta, gz_bytes, sig_envelope=envelope)
        imported = sync_daemon.bootstrap(
            "http://canonical.test",
            db_session,
            client=client,
            pubkey_bundle_path=bundle_path,
            require_signature=True,
        )

        assert imported == 1
        assert db_session.query(Disc).count() == 1
        assert sync_daemon.get_last_seq(db_session) == 7
