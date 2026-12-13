"""Tests for the CC0 snapshot generator (api/scripts/dump_cc0.py).

Wave 0 tests for SYNC-01 / SYNC-08 (plan 04-02).  The canonical side is a
file-based SQLite database in tmp_path seeded directly (same pattern as
test_bootstrap.py); the dump runs against that URL.  The pg_dump subprocess
and the healthchecks ping are doubled — no live container is required.
"""

import gzip
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Make api/scripts/ importable (same pattern as test_sync_daemon.py)
_scripts_dir = str(Path(__file__).parent.parent / "scripts")
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

import dump_cc0  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402
    Disc,
    DiscChapter,
    DiscTitle,
    DiscTrack,
    GlobalSeq,
    SyncState,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _seed_db(path: Path, discs: list[dict]) -> str:
    """Create a file-based SQLite canonical DB with the given discs.

    Each disc dict: ``{fingerprint, status, seq_num|None, chapters: int}``.
    Every disc gets one title with ``chapters`` chapters and one audio track.
    Returns the database URL.
    """
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    db.add(GlobalSeq(id=1, current_seq=len(discs)))

    for spec in discs:
        disc = Disc(
            fingerprint=spec["fingerprint"],
            format="DVD",
            status=spec.get("status", "verified"),
            seq_num=spec.get("seq_num"),
        )
        db.add(disc)
        db.flush()

        title = DiscTitle(
            disc_id=disc.id,
            title_index=1,
            title_type="main_feature",
            duration_secs=6000,
            chapter_count=spec.get("chapters", 2),
            is_main_feature=True,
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
            )
        )
        for i in range(spec.get("chapters", 2)):
            db.add(
                DiscChapter(
                    disc_title_id=title.id,
                    chapter_index=i + 1,
                    name=None,
                    start_time_secs=i * 120,
                )
            )

    db.commit()
    db.close()
    return url


def _read_sync_state(database_url: str) -> dict[str, str]:
    """Read all sync_state rows back as a dict."""
    engine = create_engine(database_url)
    db = sessionmaker(bind=engine)()
    try:
        return {row.key: row.value for row in db.query(SyncState).all()}
    finally:
        db.close()


def _snapshot_lines(path: Path) -> list[dict]:
    """Gunzip *path* and parse every NDJSON line."""
    with gzip.open(path, "rt", encoding="utf-8") as gz:
        return [json.loads(line) for line in gz if line.strip()]


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    path.with_name(path.name + ".sha256").write_text("deadbeef  x\n")


# Same pattern the implementation may delete (strangers must survive).
_MONTHLY_NAME_RE = re.compile(r"^ovid-pgdump-\d{6}\.dump$")


# ---------------------------------------------------------------------------
# Task 1 — weekly snapshot contract (SYNC-01)
# ---------------------------------------------------------------------------

class TestSnapshotContract:
    def test_hash_of_file_matches_sidecar_and_sync_state(self, tmp_path):
        """Pitfall 1 regression lock: re-hashing the .gz equals the sidecar
        equals sync_state snapshot_sha256."""
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-A", "seq_num": 1},
            {"fingerprint": "dvd-B", "seq_num": 2},
        ])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        dump_cc0.dump_discs(url, str(gz_path))

        digest = hashlib.sha256(gz_path.read_bytes()).hexdigest()
        sidecar = Path(str(gz_path) + ".sha256")
        assert sidecar.read_text() == f"{digest}  {gz_path.name}\n"
        state = _read_sync_state(url)
        assert state["snapshot_sha256"] == digest

    def test_header_line_first(self, tmp_path):
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-A", "seq_num": 1},
            {"fingerprint": "dvd-B", "seq_num": 2},
            {"fingerprint": "dvd-C", "seq_num": 3},
        ])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        dump_cc0.dump_discs(url, str(gz_path))

        lines = _snapshot_lines(gz_path)
        header = lines[0]
        assert header["type"] == "snapshot_header"
        assert header["protocol_version"] == 1
        assert header["record_count"] == len(lines) - 1

    def test_rejected_excluded_and_chapters_present(self, tmp_path):
        """D-03: rejected never published, disputed included; every disc
        line's titles carry their chapter arrays (no N+1 lazy load)."""
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-VERIFIED", "status": "verified", "seq_num": 1},
            {"fingerprint": "dvd-REJECTED", "status": "rejected", "seq_num": 2},
            {"fingerprint": "dvd-DISPUTED", "status": "disputed", "seq_num": 3},
        ])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        dump_cc0.dump_discs(url, str(gz_path))

        lines = _snapshot_lines(gz_path)
        records = [rec for rec in lines if rec.get("type") == "disc"]
        fingerprints = {rec["fingerprint"] for rec in records}
        assert "dvd-REJECTED" not in fingerprints
        assert "dvd-DISPUTED" in fingerprints
        assert "dvd-VERIFIED" in fingerprints
        for rec in records:
            assert rec["titles"], rec["fingerprint"]
            for title in rec["titles"]:
                assert len(title["chapters"]) == 2

    def test_keys_atomic_all_six(self, tmp_path, monkeypatch):
        """D-09: all six keys exist after a successful dump; snapshot_url
        starts with SNAPSHOT_BASE_URL; every value fits String(255)."""
        monkeypatch.setenv("SNAPSHOT_BASE_URL", "https://snap.example.com")
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-A", "seq_num": 1},
        ])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        metadata = dump_cc0.dump_discs(url, str(gz_path))

        state = _read_sync_state(url)
        assert set(state) == {
            "snapshot_url",
            "snapshot_seq",
            "snapshot_size_bytes",
            "snapshot_record_count",
            "snapshot_sha256",
            "snapshot_generated_at",
        }
        parsed_snap = urlparse(state["snapshot_url"])
        assert parsed_snap.scheme == "https"
        assert parsed_snap.netloc == "snap.example.com"
        assert state["snapshot_url"].startswith("https://snap.example.com/")
        for key, value in state.items():
            assert len(value) < 255, key
        assert metadata == state

    def test_batching(self, tmp_path, caplog):
        """Keyset loop with a synthetic batch size: 4 seq discs + 1 null-seq
        -> every representable line appears exactly once, ordered by
        seq_num; the null-seq disc is logged at WARNING (research A4) and
        excluded — the locked v1 record shape (SyncDiffRecord.seq_num: int)
        cannot carry it and the diff feed's `seq_num > since` never emits
        it either, while record_count stays equal to the lines written."""
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-S1", "seq_num": 1},
            {"fingerprint": "dvd-S2", "seq_num": 2},
            {"fingerprint": "dvd-NULL", "seq_num": None},
            {"fingerprint": "dvd-S3", "seq_num": 3},
            {"fingerprint": "dvd-S4", "seq_num": 4},
        ])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        with caplog.at_level("WARNING", logger="ovid.dump_cc0"):
            dump_cc0.dump_discs(url, str(gz_path), batch_size=2)

        assert "dump_null_seq_discs count=1" in caplog.text
        assert "dump_null_seq_excluded" in caplog.text

        lines = _snapshot_lines(gz_path)
        records = [rec for rec in lines if rec.get("type") == "disc"]
        assert len(records) == 4
        assert [rec["seq_num"] for rec in records] == [1, 2, 3, 4]
        assert "dvd-NULL" not in {rec["fingerprint"] for rec in records}
        # Gate-2 invariant: header count == lines actually written.
        assert lines[0]["record_count"] == 4


class TestRetention:
    def _make_root(self, root: Path) -> tuple[list[Path], list[Path]]:
        weeklies = [root / "2026" / f"ovid-snapshot-202601{d:02d}.ndjson.gz"
                    for d in range(1, 13)]  # 12 weekly
        monthlies = []
        for y, m in [(2025, mm) for mm in range(1, 13)] + [(2026, mm) for mm in range(1, 4)]:
            monthlies.append(root / str(y) / f"ovid-pgdump-{y}{m:02d}.dump")  # 15 monthly
        for p in weeklies + monthlies:
            _touch(p)
        # Strangers that must never be touched:
        _touch(root / "ovid-snapshot-notadate.ndjson.gz")
        _touch(root / "2026" / "ovid-pgdump-bogus.dump")
        _touch(root / "notes.txt")
        return weeklies, monthlies

    def test_retention_keeps_counts(self, tmp_path):
        """Keep last 8 weekly + 12 monthly by filename date; dry_run lists
        without deleting; nothing else is touched (T-04-08)."""
        root = tmp_path / "snapshots"
        weeklies, monthlies = self._make_root(root)

        expected_delete = {
            # oldest 4 weekly and oldest 3 monthly, plus their sidecars
            *[str(p) for p in weeklies[:4]],
            *[str(p.with_name(p.name + ".sha256")) for p in weeklies[:4]],
            *[str(p) for p in monthlies[:3]],
            *[str(p.with_name(p.name + ".sha256")) for p in monthlies[:3]],
        }

        listed = dump_cc0.prune_snapshots(str(root), dry_run=True)
        assert set(listed) == expected_delete
        # dry_run deleted nothing
        assert all(p.exists() for p in weeklies + monthlies)

        deleted = dump_cc0.prune_snapshots(str(root))
        assert set(deleted) == expected_delete

        remaining_weekly = sorted(
            p.name for p in (root / "2026").glob("ovid-snapshot-*.ndjson.gz")
        )
        assert len(remaining_weekly) == 8
        assert remaining_weekly == [p.name for p in weeklies[4:]]
        remaining_monthly = {
            str(p.relative_to(root))
            for p in root.rglob("ovid-pgdump-*.dump")
            if _MONTHLY_NAME_RE.match(p.name)
        }
        assert remaining_monthly == {str(p.relative_to(root)) for p in monthlies[3:]}
        assert len(remaining_monthly) == 12
        # Strangers untouched
        assert (root / "ovid-snapshot-notadate.ndjson.gz").exists()
        assert (root / "2026" / "ovid-pgdump-bogus.dump").exists()
        assert (root / "notes.txt").exists()


class TestPing:
    def test_ping_skipped_when_unset(self, monkeypatch):
        monkeypatch.delenv("HEALTHCHECK_DUMP_PING_URL", raising=False)

        def _boom(*args, **kwargs):
            raise AssertionError("httpx.get must not be called when unset")

        monkeypatch.setattr(httpx, "get", _boom)
        assert dump_cc0._ping("HEALTHCHECK_DUMP_PING_URL") is None

    def test_ping_never_raises(self, monkeypatch, caplog):
        """D-22: a monitoring outage logs (env NAME only) and returns."""
        monkeypatch.setenv("HEALTHCHECK_DUMP_PING_URL", "https://hc.example/uuid")

        def _down(url, **kwargs):
            raise httpx.ConnectError("monitoring is down")

        monkeypatch.setattr(httpx, "get", _down)
        with caplog.at_level("WARNING", logger="ovid.dump_cc0"):
            assert dump_cc0._ping("HEALTHCHECK_DUMP_PING_URL") is None
        assert "HEALTHCHECK_DUMP_PING_URL" in caplog.text
        assert "hc.example" not in caplog.text


# ---------------------------------------------------------------------------
# Task 2 — monthly release (SYNC-08)
# ---------------------------------------------------------------------------

class TestMonthly:
    def test_monthly_mode_produces_four_artifacts(self, tmp_path, monkeypatch):
        """Monthly run: ndjson.gz + sidecar + ovid-pgdump-YYYYMM.dump +
        sidecar; subprocess targets `exec -T db pg_dump ... -Fc`; digests
        match the produced bytes; keys + latest symlink + success ping."""
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-A", "seq_num": 1},
            {"fingerprint": "dvd-B", "seq_num": 2},
        ])
        root = tmp_path / "snapshots"

        payload = b"PGDUMP-CUSTOM-FORMAT-BYTES"
        calls = []

        def fake_pg_dump(dest):
            calls.append(dest)
            Path(dest).write_bytes(payload)

        pings = []
        monkeypatch.setattr(dump_cc0, "run_pg_dump", fake_pg_dump)
        monkeypatch.setattr(
            dump_cc0, "_ping",
            lambda url_env="HEALTHCHECK_DUMP_PING_URL", suffix="": pings.append(suffix),
        )

        rc = dump_cc0.run_monthly(url, str(root))
        assert rc == 0
        assert len(calls) == 1

        state = _read_sync_state(url)
        generated_at = state["snapshot_generated_at"]
        year = generated_at[:4]
        ndjson = root / year / f"ovid-snapshot-{generated_at[:10].replace('-', '')}.ndjson.gz"
        dump = root / year / f"ovid-pgdump-{generated_at[:7].replace('-', '')}.dump"

        assert ndjson.exists() and Path(str(ndjson) + ".sha256").exists()
        assert dump.exists() and Path(str(dump) + ".sha256").exists()
        assert Path(str(ndjson) + ".sha256").read_text().startswith(
            hashlib.sha256(ndjson.read_bytes()).hexdigest()
        )
        assert Path(str(dump) + ".sha256").read_text() == (
            f"{hashlib.sha256(payload).hexdigest()}  {dump.name}\n"
        )

        # latest symlink points at the dated file (relative target)
        latest = root / "latest"
        assert latest.is_symlink()
        assert os.readlink(latest) == f"{year}/{ndjson.name}"

        # NDJSON-only key contract (SYNC-02 unchanged) — exactly six keys.
        assert set(state) == {
            "snapshot_url", "snapshot_seq", "snapshot_size_bytes",
            "snapshot_record_count", "snapshot_sha256", "snapshot_generated_at",
        }
        # Success ping, no /fail.
        assert pings == [""]

        # The subprocess command shape: exec -T db pg_dump ... -Fc
        cmd = dump_cc0._pg_dump_command()
        i = cmd.index("exec")
        assert cmd[i : i + 4] == ["exec", "-T", "db", "pg_dump"]
        assert "-Fc" in cmd
        for private_tbl in (
            "users",
            "user_oauth_links",
            "pending_account_links",
            "auth_codes",
            "oauth_states",
            "mastodon_oauth_clients",
            "disc_edits",
            "disc_votes",
            "federation_outbox",
        ):
            assert f"--exclude-table={private_tbl}" in cmd

    def test_monthly_pgdump_failure_aborts_before_key_write(self, tmp_path, monkeypatch):
        """Non-zero pg_dump -> no sync_state keys, no latest symlink move,
        non-zero return, /fail ping attempted."""
        url = _seed_db(tmp_path / "canon.db", [
            {"fingerprint": "dvd-A", "seq_num": 1},
        ])
        root = tmp_path / "snapshots"

        def fail_pg_dump(dest):
            raise dump_cc0.PgDumpError("pg_dump exited 1")

        pings = []
        monkeypatch.setattr(dump_cc0, "run_pg_dump", fail_pg_dump)
        monkeypatch.setattr(
            dump_cc0, "_ping",
            lambda url_env="HEALTHCHECK_DUMP_PING_URL", suffix="": pings.append(suffix),
        )

        rc = dump_cc0.run_monthly(url, str(root))
        assert rc != 0
        assert _read_sync_state(url) == {}
        assert not (root / "latest").exists()
        assert pings == ["/fail"]


# ---------------------------------------------------------------------------
# Hybrid PQC signing integration (ADR-0002)
# ---------------------------------------------------------------------------

class TestSnapshotSigning:
    def test_half_configured_key_env_raises(self, tmp_path, monkeypatch):
        """Setting only one signing key env var must fail loudly (never half-sign)."""
        url = _seed_db(tmp_path / "canon.db", [{"fingerprint": "dvd-A", "seq_num": 1}])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        monkeypatch.setenv("OVID_SIGNING_MLDSA87_KEY_PATH", str(tmp_path / "mldsa87.key.pem"))
        monkeypatch.delenv("OVID_SIGNING_ED25519_KEY_PATH", raising=False)

        with pytest.raises(dump_cc0.PqcSigningError, match="half-sign"):
            dump_cc0.dump_discs(url, str(gz_path))

    def test_dump_discs_writes_sig_json_sidecar(self, tmp_path, monkeypatch):
        """When both signing keys are set, dump_discs writes <artifact>.sig.json."""
        from app.pqc_signing import generate_hybrid_keypair, supports_mldsa87, verify_file_signature

        url = _seed_db(tmp_path / "canon.db", [{"fingerprint": "dvd-A", "seq_num": 1}])
        gz_path = tmp_path / "ovid-snapshot-test.ndjson.gz"

        if supports_mldsa87():
            keys = generate_hybrid_keypair(tmp_path / "keys", key_id="snap-test-v1")
            monkeypatch.setenv("OVID_SIGNING_MLDSA87_KEY_PATH", keys["mldsa87_private_key"])
            monkeypatch.setenv("OVID_SIGNING_ED25519_KEY_PATH", keys["ed25519_private_key"])
            monkeypatch.setenv("OVID_SIGNING_KEY_ID", "snap-test-v1")

            dump_cc0.dump_discs(url, str(gz_path))

            sig_path = Path(str(gz_path) + ".sig.json")
            assert sig_path.is_file()
            verified = verify_file_signature(gz_path, sig_path, keys["pubkey_bundle"])
            assert verified["key_id"] == "snap-test-v1"
        else:
            monkeypatch.setenv("OVID_SIGNING_MLDSA87_KEY_PATH", "/tmp/mldsa.key")
            monkeypatch.setenv("OVID_SIGNING_ED25519_KEY_PATH", "/tmp/ed.key")
            monkeypatch.setenv("OVID_SIGNING_KEY_ID", "snap-test-v1")

            def _fake_sign(file_path, mldsa, ed, key_id="ovid-snapshot-v1", output_path=None):
                out = Path(output_path or f"{file_path}.sig.json")
                out.write_text(json.dumps({"version": 1, "key_id": key_id}))
                return {"version": 1, "key_id": key_id}

            monkeypatch.setattr(dump_cc0, "sign_file", _fake_sign)
            dump_cc0.dump_discs(url, str(gz_path))
            assert Path(str(gz_path) + ".sig.json").is_file()

    def test_prune_snapshots_deletes_sig_json_sidecars(self, tmp_path):
        """Retention pruning deletes .sig.json sidecars alongside expired artifacts."""
        root = tmp_path / "snapshots"
        weeklies = [
            root / "2026" / f"ovid-snapshot-202601{d:02d}.ndjson.gz"
            for d in range(1, 11)
        ]
        for p in weeklies:
            _touch(p)
            p.with_name(p.name + ".sig.json").write_text('{"version": 1}\n')

        deleted = dump_cc0.prune_snapshots(str(root), weekly_keep=8, monthly_keep=12)
        for old in weeklies[:2]:
            assert str(old) in deleted
            assert str(old.with_name(old.name + ".sha256")) in deleted
            assert str(old.with_name(old.name + ".sig.json")) in deleted
            assert not old.with_name(old.name + ".sig.json").exists()
        for kept in weeklies[2:]:
            assert kept.with_name(kept.name + ".sig.json").exists()
