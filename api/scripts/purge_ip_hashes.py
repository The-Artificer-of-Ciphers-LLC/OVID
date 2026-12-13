"""Purge expired anti-Sybil ``ip_hash`` values from ``disc_edits``.

Clears ``disc_edits.ip_hash`` (setting it to ``NULL``) on audit rows older
than ``retention_days`` (default: 90 days) while preserving the audit rows
themselves. Designed for daily host cron execution via
``deploy/purge_ip_hashes.sh``.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, update
from sqlalchemy.orm import Session

# Ensure /app (or api/) is on sys.path when invoked as a script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models import DiscEdit  # noqa: E402

logger = logging.getLogger("ovid.purge_ip_hashes")

DEFAULT_RETENTION_DAYS = 90


def purge_expired_ip_hashes(
    db: Session,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> int:
    """Null out ``disc_edits.ip_hash`` for rows older than ``retention_days``.

    Preserves the ``DiscEdit`` audit rows and all other columns; only
    ``ip_hash`` is cleared. Returns the count of matching/purged rows.
    """
    if retention_days < 1:
        raise ValueError("retention_days must be >= 1")

    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    cutoff = reference - timedelta(days=retention_days)

    predicate = (
        DiscEdit.ip_hash.is_not(None),
        DiscEdit.created_at < cutoff,
    )

    if dry_run:
        count = db.query(func.count(DiscEdit.id)).filter(*predicate).scalar()
        return int(count or 0)

    result = db.execute(
        update(DiscEdit).where(*predicate).values(ip_hash=None)
    )
    db.commit()
    return int(result.rowcount or 0)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for scheduled ``disc_edits.ip_hash`` retention purge."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Null out expired disc_edits.ip_hash values.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_RETENTION_DAYS,
        help=f"Retention window in days (default: {DEFAULT_RETENTION_DAYS}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report how many rows would be purged without modifying the database.",
    )
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        purged = purge_expired_ip_hashes(
            db,
            retention_days=args.days,
            dry_run=args.dry_run,
        )
    finally:
        db.close()

    logger.info(
        "ip_hash_purge days=%d dry_run=%s purged=%d",
        args.days,
        args.dry_run,
        purged,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
