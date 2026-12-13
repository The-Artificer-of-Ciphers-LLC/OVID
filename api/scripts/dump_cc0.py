#!/usr/bin/env python3
"""CC0 snapshot generator — weekly NDJSON.gz dump + monthly release (D-04/D-05).

Weekly mode produces a full snapshot of the OVID disc database in exactly the
shape ``/v1/sync/diff`` emits (``build_sync_disc`` records, one per NDJSON
line, D-01), preceded by a ``snapshot_header`` line carrying
``protocol_version``, ``snapshot_seq``, ``generated_at`` and ``record_count``.
Rejected discs are excluded (D-03); disputed discs are included with their
status.  Discs are iterated in keyset batches (default 5000) inside one
REPEATABLE READ transaction so RSS stays flat and the file is never torn
(T-04-09); a pre-check logs any disc rows with ``seq_num IS NULL``
(research A4) and they are EXCLUDED from the records — the locked v1 record
shape requires an integer ``seq_num`` (``SyncDiffRecord.seq_num: int``) and
the ``/v1/sync/diff`` feed's ``seq_num > since`` filter never emits them
either, so a snapshot must not invent a line the feed cannot reproduce.
The exclusion is logged loudly, never silent.

Publishing layout (D-07): ``<snapshots-root>/YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz``
plus a sha256sum-format ``.sha256`` sidecar (D-08), then an atomic
``<snapshots-root>/latest`` symlink swap.  The digest is computed over the
COMPRESSED file bytes (Pitfall 1), and the six ``sync_state`` keys the
``/v1/sync/snapshot`` route reads are upserted atomically in one commit
(D-09) only after the artifacts are fully written.  ``snapshot_url`` follows
the D-07 layout ``<SNAPSHOT_BASE_URL>/<YYYY>/<basename>`` and is never a
``file://`` URL (Pitfall 10).

Monthly mode (``--monthly``, D-04/D-08) additionally runs ``pg_dump -Fc``
*inside the db container* via ``docker compose exec -T db pg_dump`` (the api
image ships no client binaries; the container client is version-exact) and
publishes ``<snapshots-root>/YYYY/ovid-pgdump-YYYYMM.dump`` + sidecar.  A
pg_dump failure aborts before the ``sync_state`` write and pings the fail URL.

Retention mode (``--retain``, D-07) prunes the root to the last 8 weekly +
12 monthly artifacts by filename date, deleting only exact pattern matches
(T-04-08); ``--dry-run`` lists without deleting.

Completion pings the dead-man switch (D-22); a ping outage never fails the
dump and URLs are never logged (env var names only, T-04-07).

The dump content is licensed CC0 — see the project LICENSE for details.

Usage:
    python scripts/dump_cc0.py                       # weekly -> ./snapshots
    python scripts/dump_cc0.py --snapshots-root /srv/snapshots
    python scripts/dump_cc0.py --snapshots-root /srv/snapshots --monthly
    python scripts/dump_cc0.py --snapshots-root /srv/snapshots --retain --dry-run

Environment:
    DATABASE_URL              SQLAlchemy database URL (required)
    SNAPSHOT_BASE_URL         Public base URL for snapshot hosting
                              (default: https://snapshots.oviddb.org)
    HEALTHCHECK_DUMP_PING_URL Dead-man success URL; /fail suffix on
                              failure (optional — unset skips pinging)
    OVID_COMPOSE_PROJECT_DIR  Repo root holding docker-compose.yml, for the
                              monthly pg_dump exec (default: repo root here)
    OVID_DB_USER / OVID_DB_NAME  db-container pg_dump target (compose defaults)
"""

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import subprocess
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

import httpx  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import selectinload, sessionmaker  # noqa: E402

from app.models import Disc, DiscTitle, GlobalSeq, SyncState  # noqa: E402
from app.pqc_signing import PqcSigningError, sign_file  # noqa: E402
from app.sync import build_sync_disc  # noqa: E402

logger = logging.getLogger("ovid.dump_cc0")

# v1 wire contract (D-01/D-21): first NDJSON line discriminator + version.
SNAPSHOT_HEADER_TYPE = "snapshot_header"
PROTOCOL_VERSION = 1

_HASH_CHUNK_SIZE = 1024 * 1024

# Keyset batch size for the dump loop (Pattern 1.4); injectable for tests.
DEFAULT_BATCH_SIZE = 5000

# Retention counts (D-07).
RETAIN_WEEKLY = 8
RETAIN_MONTHLY = 12

# Dead-man switch env var (D-22) — only the NAME is ever logged (T-04-07).
DUMP_PING_URL_ENV = "HEALTHCHECK_DUMP_PING_URL"

# Exact filename patterns retention may delete (T-04-08).
_WEEKLY_RE = re.compile(r"^ovid-snapshot-(\d{8})\.ndjson\.gz$")
_MONTHLY_RE = re.compile(r"^ovid-pgdump-(\d{6})\.dump$")

_DEFAULT_SNAPSHOT_BASE_URL = "https://snapshots.oviddb.org"


class PgDumpError(RuntimeError):
    """The db-container pg_dump subprocess failed."""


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


def _write_sidecar(artifact_path: str) -> str:
    """Write the sha256sum-format sidecar (D-08); return the digest."""
    digest = _hash_file(artifact_path)
    sidecar_path = artifact_path + ".sha256"
    with open(sidecar_path, "w", encoding="utf-8") as f:
        f.write(f"{digest}  {os.path.basename(artifact_path)}\n")
    return digest


def _maybe_sign_artifact(artifact_path: str) -> str | None:
    """Optionally sign *artifact_path* with hybrid ML-DSA-87+Ed25519 (ADR-0002).

    Reads ``OVID_SIGNING_MLDSA87_KEY_PATH``, ``OVID_SIGNING_ED25519_KEY_PATH``,
    and ``OVID_SIGNING_KEY_ID`` (default ``"ovid-snapshot-v1"``).
    If neither key path is set, returns None. If only one is set, raises
    ``PqcSigningError`` (never half-sign).
    """
    mldsa_key = os.environ.get("OVID_SIGNING_MLDSA87_KEY_PATH", "").strip()
    ed_key = os.environ.get("OVID_SIGNING_ED25519_KEY_PATH", "").strip()
    if not mldsa_key and not ed_key:
        return None
    if not mldsa_key or not ed_key:
        raise PqcSigningError(
            "Both OVID_SIGNING_MLDSA87_KEY_PATH and OVID_SIGNING_ED25519_KEY_PATH "
            "must be set together (refusing to half-sign)"
        )
    key_id = os.environ.get("OVID_SIGNING_KEY_ID", "").strip() or "ovid-snapshot-v1"
    sig_path = f"{artifact_path}.sig.json"
    sign_file(artifact_path, mldsa_key, ed_key, key_id=key_id, output_path=sig_path)
    logger.info("snapshot_signed path=%s key_id=%s", sig_path, key_id)
    return sig_path


def _default_output_path() -> str:
    """Dated snapshot filename in the current directory (D-07 naming)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"ovid-snapshot-{stamp}.ndjson.gz"


def _ping(url_env: str = DUMP_PING_URL_ENV, suffix: str = "") -> None:
    """Best-effort dead-man ping (D-22).

    Unset env var is a silent no-op (dev).  Any httpx error is logged by
    env var NAME only — never the URL (T-04-07) — and swallowed: a
    monitoring outage must never fail the dump.
    """
    url = os.environ.get(url_env)
    if not url:
        return
    try:
        httpx.get(url + suffix, timeout=5.0)
    except httpx.HTTPError:
        logger.warning("dump_ping_failed env=%s suffix=%s", url_env, suffix or "success")


# ---------------------------------------------------------------------------
# pg_dump via the db container (Pattern 1.8 — no client install in api image)
# ---------------------------------------------------------------------------

def _default_compose_project_dir() -> str:
    """Repo root (parent of api/) — where docker-compose.yml lives."""
    return os.path.dirname(_api_root)


_PRIVATE_PGDUMP_TABLES = (
    "users",
    "user_oauth_links",
    "pending_account_links",
    "auth_codes",
    "oauth_states",
    "mastodon_oauth_clients",
    "disc_edits",
    "disc_votes",
    "federation_outbox",
)


def _pg_dump_command() -> list[str]:
    """Compose invocation running pg_dump inside the postgres:16-alpine db
    container (client >= server rule; T-04-SC: no new image surface)."""
    project_dir = os.environ.get("OVID_COMPOSE_PROJECT_DIR") or _default_compose_project_dir()
    exclude_flags = [f"--exclude-table={tbl}" for tbl in _PRIVATE_PGDUMP_TABLES]
    return [
        "docker", "compose",
        "--project-directory", project_dir,
        "-f", "docker-compose.yml",
        "-f", "docker-compose.prod.yml",
        "exec", "-T", "db",
        "pg_dump",
        "-U", os.environ.get("OVID_DB_USER", "ovid"),
        "-Fc",
        *exclude_flags,
        os.environ.get("OVID_DB_NAME", "ovid"),
    ]


def run_pg_dump(dest: str) -> None:
    """Write a PostgreSQL custom-format dump to *dest* via the db container.

    Raises PgDumpError on a non-zero exit and removes the partial file.
    Injectable seam for tests (the subprocess is never exercised there).
    """
    cmd = _pg_dump_command()
    logger.info("pg_dump_start dest=%s", dest)
    with open(dest, "wb") as out:
        result = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        if os.path.exists(dest):
            os.remove(dest)
        raise PgDumpError(
            f"pg_dump exited {result.returncode}: {(result.stderr or '').strip()[:200]}"
        )


# ---------------------------------------------------------------------------
# NDJSON generation (D-01/D-03, keyset batching, Pitfall 1 hash)
# ---------------------------------------------------------------------------

def _open_session(database_url: str | None):
    """Session on a standalone engine, REPEATABLE READ where supported."""
    engine = make_engine(database_url)
    SessionFactory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    session = SessionFactory()
    try:
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    except Exception:
        logger.info("REPEATABLE READ not supported (likely SQLite); using default isolation")
        session.close()
        session = SessionFactory()
    return session


def _batch_query(session):
    """Non-rejected discs with every relationship build_sync_disc touches
    eager-loaded (Pattern 1.3 — kills the legacy N+1 lazy loads)."""
    return (
        session.query(Disc)
        .options(
            selectinload(Disc.titles).selectinload(DiscTitle.tracks),
            selectinload(Disc.titles).selectinload(DiscTitle.chapters),
            selectinload(Disc.releases),
            selectinload(Disc.disc_set),
        )
        .filter(Disc.status != "rejected")
    )


def _write_ndjson(
    session,
    output_path: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
    generated_at: str | None = None,
) -> dict[str, str]:
    """Write the dated .ndjson.gz + sidecar; return the six-key metadata.

    Does NOT touch sync_state — key publication is a separate step so the
    monthly flow can abort before it if pg_dump fails.
    """
    seq_row = session.query(GlobalSeq).filter_by(id=1).first()
    current_seq = seq_row.current_seq if seq_row else 0

    generated_at = generated_at or datetime.now(timezone.utc).isoformat()

    # Research A4 pre-check: seq_num IS NULL discs cannot be represented in
    # the v1 record shape (SyncDiffRecord.seq_num is a required int) and the
    # diff feed's `seq_num > since` never emits them either — log loudly and
    # exclude so a single bad row never kills the weekly dump.
    null_seq_count = session.query(Disc).filter(Disc.seq_num.is_(None)).count()
    if null_seq_count:
        logger.warning("dump_null_seq_discs count=%d", null_seq_count)
        logger.warning(
            "dump_null_seq_excluded count=%d reason=v1_record_requires_int_seq_num",
            null_seq_count,
        )

    # D-03: rejected discs are never published; disputed ones are.
    # record_count counts exactly the lines written below (gate-2 equality).
    record_count = (
        session.query(Disc)
        .filter(Disc.status != "rejected", Disc.seq_num.isnot(None))
        .count()
    )

    # D-01: header line first, snake_case keys, protocol_version on the
    # wire (D-21).  record_count is the number of disc lines that follow.
    header = {
        "type": SNAPSHOT_HEADER_TYPE,
        "protocol_version": PROTOCOL_VERSION,
        "snapshot_seq": current_seq,
        "generated_at": generated_at,
        "record_count": record_count,
    }

    written = 0
    with gzip.open(output_path, "wt", encoding="utf-8") as gz:
        gz.write(json.dumps(header) + "\n")

        # Keyset batches (Pattern 1.4): seq_num > last, ORDER BY seq_num,
        # inside the single REPEATABLE READ transaction — flat RSS, no tear.
        last_seq = None
        while True:
            query = _batch_query(session).filter(Disc.seq_num.isnot(None))
            if last_seq is not None:
                query = query.filter(Disc.seq_num > last_seq)
            batch = query.order_by(Disc.seq_num.asc()).limit(batch_size).all()
            if not batch:
                break
            for disc in batch:
                gz.write(build_sync_disc(disc).model_dump_json() + "\n")
                written += 1
            last_seq = batch[-1].seq_num
            logger.debug("dump_batch last_seq=%s written=%d", last_seq, written)
            if len(batch) < batch_size:
                break

    if written != record_count:
        logger.warning(
            "dump_count_mismatch header=%d written=%d", record_count, written
        )

    # Pitfall 1 fix: hash the finished .gz file, not the decompressed
    # lines — this is the digest mirror gate 1 verifies (D-08/D-13).
    digest = _write_sidecar(output_path)
    file_size = os.path.getsize(output_path)

    # D-07 layout: <base>/<YYYY>/<basename>; never file:// (Pitfall 10).
    base_url = os.environ.get("SNAPSHOT_BASE_URL", _DEFAULT_SNAPSHOT_BASE_URL)
    snapshot_url = f"{base_url.rstrip('/')}/{generated_at[:4]}/{os.path.basename(output_path)}"

    return {
        "snapshot_url": snapshot_url,
        "snapshot_seq": str(current_seq),
        "snapshot_size_bytes": str(file_size),
        "snapshot_record_count": str(record_count),
        "snapshot_sha256": digest,
        "snapshot_generated_at": generated_at,
    }


def _write_snapshot_keys(session, metadata: dict[str, str]) -> None:
    """D-09: upsert all six keys, ONE commit — PostgreSQL makes the snapshot
    route's all-five-or-404 rule unbreakable."""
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


def _swap_latest(snapshots_root: str, relative_target: str) -> None:
    """Atomically move <root>/latest to *relative_target* (D-07): temp
    symlink + os.replace, so a mirror never observes a missing/partial link."""
    link_path = os.path.join(snapshots_root, "latest")
    tmp_path = f"{link_path}.tmp.{os.getpid()}"
    if os.path.islink(tmp_path) or os.path.exists(tmp_path):
        os.remove(tmp_path)
    os.symlink(relative_target, tmp_path)
    os.replace(tmp_path, link_path)


def dump_discs(
    database_url: str | None,
    output_path: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, str]:
    """Export non-rejected discs to gzipped NDJSON and publish metadata.

    Writes *output_path* (``.ndjson.gz``) plus a ``<output_path>.sha256``
    sidecar, then upserts the six snapshot ``sync_state`` keys in a single
    transaction.  Importable for tests (SYNC-01).

    Returns:
        The six-key metadata mapping written to ``sync_state``.
    """
    session = _open_session(database_url)
    try:
        metadata = _write_ndjson(session, output_path, batch_size)
        _maybe_sign_artifact(output_path)
        _write_snapshot_keys(session, metadata)

        logger.info(
            "dump_complete records=%s size_bytes=%s sha256=%s seq=%s path=%s",
            metadata["snapshot_record_count"],
            metadata["snapshot_size_bytes"],
            metadata["snapshot_sha256"],
            metadata["snapshot_seq"],
            output_path,
        )
        print(
            f"Dump complete: {metadata['snapshot_record_count']} records, "
            f"{metadata['snapshot_size_bytes']} bytes, "
            f"sha256={metadata['snapshot_sha256']}, "
            f"url={metadata['snapshot_url']}"
        )
        return metadata

    finally:
        session.close()


# ---------------------------------------------------------------------------
# Retention (D-07, T-04-08)
# ---------------------------------------------------------------------------

def prune_snapshots(
    snapshots_root: str,
    weekly_keep: int = RETAIN_WEEKLY,
    monthly_keep: int = RETAIN_MONTHLY,
    dry_run: bool = False,
) -> list[str]:
    """Prune the root to the last *weekly_keep* weekly + *monthly_keep*
    monthly artifacts by filename date.

    Deletes ONLY filenames matching the exact dated patterns (and their
    ``.sha256`` sidecars) anywhere under the root; every other file —
    including the ``latest`` symlink — is left untouched.  ``dry_run``
    returns the would-delete list without deleting.
    """

    def _group(pattern: re.Pattern) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for dirpath, _dirnames, filenames in os.walk(snapshots_root):
            for name in filenames:
                match = pattern.match(name)
                if match:
                    groups.setdefault(match.group(1), []).append(
                        os.path.join(dirpath, name)
                    )
        return groups

    def _excess(groups: dict[str, list[str]], keep: int) -> list[str]:
        excess: list[str] = []
        for date in sorted(groups, reverse=True)[keep:]:
            for path in groups[date]:
                excess.append(path)
                for ext in (".sha256", ".sig.json"):
                    sidecar = path + ext
                    if os.path.exists(sidecar):
                        excess.append(sidecar)
        return sorted(excess)

    to_delete = _excess(_group(_WEEKLY_RE), weekly_keep) + _excess(
        _group(_MONTHLY_RE), monthly_keep
    )

    if not dry_run:
        for path in to_delete:
            os.remove(path)
    logger.info(
        "retention_prune root=%s selected=%d dry_run=%s",
        snapshots_root,
        len(to_delete),
        dry_run,
    )
    return to_delete


# ---------------------------------------------------------------------------
# Monthly release (D-04/D-08, SYNC-08)
# ---------------------------------------------------------------------------

def run_monthly(
    database_url: str | None,
    snapshots_root: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> int:
    """Monthly CC0 release: weekly-shape NDJSON + pg_dump + two sidecars.

    Order is the abort contract (T-04-09): artifacts first, then the six
    sync_state keys, then the symlink, then the ping.  A pg_dump failure
    aborts BEFORE the key write and pings the fail URL (D-22).  Only the
    NDJSON keys go into sync_state — the snapshot route contract stays
    NDJSON-only (SYNC-02 unchanged).

    Returns a process exit code (0 on success).
    """
    now = datetime.now(timezone.utc)
    year = now.strftime("%Y")
    weekly_name = f"ovid-snapshot-{now:%Y%m%d}.ndjson.gz"
    monthly_name = f"ovid-pgdump-{now:%Y%m}.dump"

    year_dir = os.path.join(snapshots_root, year)
    os.makedirs(year_dir, exist_ok=True)
    ndjson_path = os.path.join(year_dir, weekly_name)
    dump_path = os.path.join(year_dir, monthly_name)

    # 1. NDJSON artifact (keys NOT yet written — pg_dump can still abort).
    session = _open_session(database_url)
    try:
        metadata = _write_ndjson(
            session, ndjson_path, batch_size, generated_at=now.isoformat()
        )
    finally:
        session.close()

    # 2. pg_dump inside the db container; failure aborts before any publish.
    try:
        run_pg_dump(dump_path)
    except PgDumpError as exc:
        logger.error("monthly_pg_dump_failed error=%s", exc)
        _ping(suffix="/fail")
        return 1
    dump_digest = _write_sidecar(dump_path)
    _maybe_sign_artifact(ndjson_path)
    _maybe_sign_artifact(dump_path)

    # 3. Six sync_state keys, one commit (NDJSON contract, SYNC-02).
    session = _open_session(database_url)
    try:
        _write_snapshot_keys(session, metadata)
    finally:
        session.close()

    # 4. /latest symlink swap + logs + success ping (keys first, then ping).
    _swap_latest(snapshots_root, f"{year}/{weekly_name}")
    logger.info(
        "monthly_release ndjson=%s ndjson_sha256=%s pgdump=%s pgdump_sha256=%s",
        ndjson_path,
        metadata["snapshot_sha256"],
        dump_path,
        dump_digest,
    )
    print(
        f"Monthly release complete: ndjson={ndjson_path} dump={dump_path} "
        f"sha256={metadata['snapshot_sha256']}/{dump_digest}"
    )
    _ping()
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Export OVID disc database as CC0-licensed gzipped NDJSON "
        "(weekly snapshot; --monthly adds the pg_dump release)"
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Explicit output file path for the .ndjson.gz — overrides the "
        "--snapshots-root dated layout and skips the latest symlink swap "
        "(tests/dev)",
    )
    parser.add_argument(
        "--snapshots-root",
        default="./snapshots",
        help="Root directory for the dated YYYY/ layout and latest symlink "
        "(default: ./snapshots)",
    )
    parser.add_argument(
        "--monthly",
        action="store_true",
        help="Monthly release mode: NDJSON + pg_dump -Fc (via the db "
        "container) + sidecars (SYNC-08)",
    )
    parser.add_argument(
        "--retain",
        action="store_true",
        help="Retention mode: prune the snapshots root to the last "
        f"{RETAIN_WEEKLY} weekly + {RETAIN_MONTHLY} monthly artifacts",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="With --retain: list what would be deleted, delete nothing",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Keyset batch size for the dump loop (default: {DEFAULT_BATCH_SIZE})",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    if args.retain:
        deleted = prune_snapshots(args.snapshots_root, dry_run=args.dry_run)
        prefix = "[dry-run] would delete" if args.dry_run else "deleted"
        for path in deleted:
            print(f"{prefix}: {path}")
        print(f"Retention: {len(deleted)} files ({prefix.split()[-1]})")
        return

    if args.monthly:
        sys.exit(run_monthly(None, args.snapshots_root, batch_size=args.batch_size))

    if args.output:
        output_path = args.output
    else:
        now = datetime.now(timezone.utc)
        year = now.strftime("%Y")
        year_dir = os.path.join(args.snapshots_root, year)
        os.makedirs(year_dir, exist_ok=True)
        output_path = os.path.join(year_dir, _default_output_path())

    dump_discs(database_url=None, output_path=output_path, batch_size=args.batch_size)

    if not args.output:
        relative = os.path.relpath(output_path, args.snapshots_root)
        _swap_latest(args.snapshots_root, relative)
        logger.info("latest_symlink root=%s target=%s", args.snapshots_root, relative)

    # D-22: keys first, then ping — a monitoring outage never fails the dump.
    _ping()


if __name__ == "__main__":
    main()
