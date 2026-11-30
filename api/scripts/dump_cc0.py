#!/usr/bin/env python3
"""CC0 snapshot generator — weekly NDJSON.gz dump for mirror bootstrap (D-05).

Produces a full snapshot of the OVID disc database in exactly the shape
``/v1/sync/diff`` emits (``build_sync_disc`` records, one per NDJSON line,
D-01), preceded by a ``snapshot_header`` line carrying ``protocol_version``,
``snapshot_seq``, ``generated_at`` and ``record_count``.  Rejected discs
are excluded (D-03); disputed discs are included with their status.

After writing the ``.ndjson.gz`` the digest is computed over the COMPRESSED
file bytes (Pitfall 1 — the legacy generator hashed decompressed lines,
which breaks mirror gate 1), a sha256sum-format ``.sha256`` sidecar is
written next to the file (D-08), and the six ``sync_state`` keys the
``/v1/sync/snapshot`` route reads are upserted atomically in one commit
(D-09).  ``snapshot_url`` follows the D-07 layout
``<SNAPSHOT_BASE_URL>/<YYYY>/<basename>`` and is never a ``file://`` URL
(Pitfall 10).

The dump content is licensed CC0 — see the project LICENSE for details.

Usage:
    python scripts/dump_cc0.py --output /srv/snapshots/2026/ovid-snapshot-20261130.ndjson.gz

Environment:
    DATABASE_URL       SQLAlchemy database URL (required)
    SNAPSHOT_BASE_URL  Public base URL for snapshot hosting
                       (default: https://snapshots.oviddb.org)
"""

import argparse
import gzip
import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# sys.path bootstrap — make `app.*` importable when run as
# `python scripts/dump_cc0.py` from the api/ dir (same pattern as sync.py).
# ---------------------------------------------------------------------------
_script_dir = os.path.dirname(os.path.abspath(__file__))
_api_root = os.path.dirname(_script_dir)
if _api_root not in sys.path:
    sys.path.insert(0, _api_root)

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import selectinload, sessionmaker  # noqa: E402

from app.models import Disc, DiscTitle, GlobalSeq, SyncState  # noqa: E402
from app.sync import build_sync_disc  # noqa: E402

logger = logging.getLogger("ovid.dump_cc0")

# v1 wire contract (D-01/D-21): first NDJSON line discriminator + version.
SNAPSHOT_HEADER_TYPE = "snapshot_header"
PROTOCOL_VERSION = 1

_HASH_CHUNK_SIZE = 1024 * 1024


def make_engine(database_url: str | None = None):
    """Create a standalone engine from DATABASE_URL."""
    url = database_url or os.environ["DATABASE_URL"]
    return create_engine(url, pool_pre_ping=True)


def _hash_file(path: str) -> str:
    """SHA-256 hex digest over the file's bytes as written (compressed)."""
    sha256 = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def _default_output_path() -> str:
    """Dated snapshot filename in the current directory (D-07 naming)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"ovid-snapshot-{stamp}.ndjson.gz"


def dump_discs(database_url: str | None, output_path: str) -> dict[str, str]:
    """Export non-rejected discs to gzipped NDJSON and publish metadata.

    Writes *output_path* (``.ndjson.gz``) plus a ``<output_path>.sha256``
    sidecar, then upserts the six snapshot ``sync_state`` keys in a single
    transaction.  Importable for tests (SYNC-01).

    Returns:
        The six-key metadata mapping written to ``sync_state``.
    """
    engine = make_engine(database_url)
    SessionFactory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    # Use REPEATABLE READ for a consistent snapshot on PostgreSQL.
    # SQLite silently ignores this — catch and proceed.
    session = SessionFactory()
    try:
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    except Exception:
        logger.info("REPEATABLE READ not supported (likely SQLite); using default isolation")
        session.close()
        session = SessionFactory()

    # Read current global seq before dumping so the header's
        # snapshot_seq matches the consistent view being written.
        seq_row = session.query(GlobalSeq).filter_by(id=1).first()
        current_seq = seq_row.current_seq if seq_row else 0

        generated_at = datetime.now(timezone.utc).isoformat()

        # D-03: rejected discs are never published; disputed ones are.
        # Eager-load every relationship build_sync_disc touches
        # (Pattern 1.3 — kills the N+1 lazy loads of the legacy dump).
        discs = (
            session.query(Disc)
            .options(
                selectinload(Disc.titles).selectinload(DiscTitle.tracks),
                selectinload(Disc.titles).selectinload(DiscTitle.chapters),
                selectinload(Disc.releases),
                selectinload(Disc.disc_set),
            )
            .filter(Disc.status != "rejected")
            .order_by(Disc.seq_num.asc().nullslast())
            .all()
        )
        record_count = len(discs)

        # D-01: header line first, snake_case keys, protocol_version on the
        # wire (D-21).  record_count is the number of disc lines that follow.
        header = {
            "type": SNAPSHOT_HEADER_TYPE,
            "protocol_version": PROTOCOL_VERSION,
            "snapshot_seq": current_seq,
            "generated_at": generated_at,
            "record_count": record_count,
        }

        with gzip.open(output_path, "wt", encoding="utf-8") as gz:
            gz.write(json.dumps(header) + "\n")
            for disc in discs:
                gz.write(build_sync_disc(disc).model_dump_json() + "\n")

        # Pitfall 1 fix: hash the finished .gz file, not the decompressed
        # lines — this is the digest mirror gate 1 verifies (D-08/D-13).
        digest = _hash_file(output_path)
        file_size = os.path.getsize(output_path)

        # D-08: sha256sum-format sidecar ("<hex>  <basename>\n") at a path
        # derived from the artifact name.
        basename = os.path.basename(output_path)
        sidecar_path = output_path + ".sha256"
        with open(sidecar_path, "w", encoding="utf-8") as f:
            f.write(f"{digest}  {basename}\n")

        # D-07 layout: <base>/<YYYY>/<basename>; never file:// (Pitfall 10).
        base_url = os.environ.get("SNAPSHOT_BASE_URL", "https://snapshots.oviddb.org")
        snapshot_url = f"{base_url.rstrip('/')}/{generated_at[:4]}/{basename}"

        # D-09: all six keys upserted, ONE commit — PostgreSQL makes the
        # snapshot route's all-five-or-404 rule unbreakable.
        metadata = {
            "snapshot_url": snapshot_url,
            "snapshot_seq": str(current_seq),
            "snapshot_size_bytes": str(file_size),
            "snapshot_record_count": str(record_count),
            "snapshot_sha256": digest,
            "snapshot_generated_at": generated_at,
        }

        for key, value in metadata.items():
            # SyncState.value is String(255) (Pitfall 6) — fail loudly
            # rather than silently truncating on PostgreSQL.
            if len(value) >= 255:
                raise ValueError(
                    f"sync_state value for {key!r} exceeds 255 chars: {len(value)}"
                )
            existing = session.query(SyncState).filter_by(key=key).first()
            if existing:
                existing.value = value
            else:
                session.add(SyncState(key=key, value=value))

        session.commit()

        logger.info(
            "dump_complete records=%d size_bytes=%d sha256=%s seq=%s path=%s sidecar=%s",
            record_count,
            file_size,
            digest,
            current_seq,
            output_path,
            sidecar_path,
        )
        print(
            f"Dump complete: {record_count} records, {file_size} bytes, "
            f"sha256={digest}, url={snapshot_url}"
        )
        return metadata

    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(
        description="Export OVID disc database as CC0-licensed gzipped NDJSON"
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output file path for the .ndjson.gz (default: "
        "ovid-snapshot-YYYYMMDD.ndjson.gz in the current directory)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    output_path = args.output or _default_output_path()
    dump_discs(database_url=None, output_path=output_path)


if __name__ == "__main__":
    main()
