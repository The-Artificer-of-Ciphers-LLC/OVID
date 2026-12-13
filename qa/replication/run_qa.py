#!/usr/bin/env python3
"""10-node live replication QA runner for OVID.

Designed to run inside the ``qa-runner`` container on ``ovid-repl-qa-net``
where ``/app`` is ``api/``, ``/srv/snapshots`` is shared with
``primary-snapshots``, and all 10 PostgreSQL servers (``<node>-db:5432``)
and all 10 FastAPI instances (``http://<node>-api:8000``) are reachable.

Scenarios:
  1. Boot & Schema Check (10x /health, alembic upgrade head, users + JWTs)
  2. Primary Writes -> Direct Delta Fan-Out (mirror-1..3)
  3. CC0 Snapshot Shipping & Bootstrap (mirror-4, mirror-5)
  4. Bi-Directional Federated Push-Then-Pull (fed-1..3 -> primary -> all)
  5. Conflict Detection & Canonical-Wins (fed-2 vs fed-3)
  6. Outage / Auth Failure Recovery & Idempotency (fed-1)
  7. Tier-2 Cascading Replication (primary -> mirror-1 -> cascade-1)
  8. Concurrent Scale Burst & 10-Server Parity Matrix
  9. Multi-Iteration Soak & Mutation Chaos (3 internal iterations)
 10. Lower-Version DB / Schema-Skew Corruption Guard (mirror-5)
 11. Upstream Seq Regression Freeze & --unfreeze Recovery (mirror-3)
 12. Parity Drift Freeze (3-Strike D-19) & Recovery (mirror-2)
 13. Concurrent Sync Lock Contention (PostgreSQL Advisory Lock, mirror-4)
 14. Tier-2 Cascading Rejection Tombstone & Final 10-Node Parity Matrix
"""

from __future__ import annotations

import argparse
import hashlib
import os
import signal
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import create_engine, func, text
from sqlalchemy.orm import sessionmaker

# Ensure /app (api/) is on sys.path so app.* imports work when invoked from anywhere.
_APP_DIR = os.environ.get("OVID_APP_DIR", "/app")
if os.path.isdir(_APP_DIR) and _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

# Set required auth env vars before importing app.auth.jwt.
os.environ.setdefault("OVID_ENV", "development")
os.environ.setdefault(
    "OVID_SECRET_KEY",
    "qa-secret-key-at-least-48-bytes-long-for-repl-qa-001",
)

from app.auth.jwt import create_access_token  # noqa: E402
from app.sync import next_seq  # noqa: E402
from app.models import (  # noqa: E402
    Disc,
    DiscChapter,
    DiscSet,
    DiscTitle,
    FederationOutbox,
    GlobalSeq,
    SyncState,
    User,
)

# ---------------------------------------------------------------------------
# Cluster topology
# ---------------------------------------------------------------------------

DB_USER = os.environ.get("OVID_DB_USER", "ovid")
DB_PASSWORD = os.environ.get("OVID_DB_PASSWORD", "ovidqa")
DB_NAME = os.environ.get("OVID_DB_NAME", "ovid")
SNAPSHOT_BASE_URL = os.environ.get("SNAPSHOT_BASE_URL", "http://primary-snapshots")
SNAPSHOTS_ROOT = os.environ.get("SNAPSHOTS_ROOT", "/srv/snapshots")


@dataclass(frozen=True)
class NodeInfo:
    name: str
    mode: str  # standalone | mirror | federated
    source_url: str | None = None

    @property
    def api_url(self) -> str:
        return f"http://{self.name}-api:8000"

    @property
    def db_url(self) -> str:
        return f"postgresql://{DB_USER}:{DB_PASSWORD}@{self.name}-db:5432/{DB_NAME}"


NODES: list[NodeInfo] = [
    NodeInfo("primary", "standalone", None),
    NodeInfo("mirror-1", "mirror", "http://primary-api:8000"),
    NodeInfo("mirror-2", "mirror", "http://primary-api:8000"),
    NodeInfo("mirror-3", "mirror", "http://primary-api:8000"),
    NodeInfo("mirror-4", "mirror", "http://primary-api:8000"),
    NodeInfo("mirror-5", "mirror", "http://primary-api:8000"),
    NodeInfo("fed-1", "federated", "http://primary-api:8000"),
    NodeInfo("fed-2", "federated", "http://primary-api:8000"),
    NodeInfo("fed-3", "federated", "http://primary-api:8000"),
    NodeInfo("cascade-1", "mirror", "http://mirror-1-api:8000"),
]

NODE_MAP: dict[str, NodeInfo] = {n.name: n for n in NODES}


@dataclass
class ScenarioResult:
    name: str
    passed: bool
    duration_s: float
    detail: str


class QaContext:
    """Shared state across the 14 QA scenarios."""

    def __init__(self) -> None:
        self.tokens: dict[str, str] = {}
        self.user_ids: dict[str, uuid.UUID] = {}
        self.chaos_iter: int = 1
        self.engines = {
            n.name: create_engine(n.db_url, pool_pre_ping=True) for n in NODES
        }
        self.sessions = {
            n.name: sessionmaker(
                bind=self.engines[n.name], autocommit=False, autoflush=False
            )
            for n in NODES
        }
        self.http = httpx.Client(timeout=httpx.Timeout(30.0, read=60.0))

    def close(self) -> None:
        self.http.close()
        for eng in self.engines.values():
            eng.dispose()


# ---------------------------------------------------------------------------
# Helpers: subprocesses, SQL queries, payloads
# ---------------------------------------------------------------------------

def _node_env(node: NodeInfo, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = node.db_url
    env["OVID_MODE"] = node.mode
    if node.source_url:
        env["SYNC_SOURCE_URL"] = node.source_url
    if extra:
        env.update(extra)
    return env


def run_alembic_upgrade(node: NodeInfo) -> None:
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=_APP_DIR,
        env=_node_env(node),
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed on {node.name}: {res.stderr or res.stdout}"
        )


def run_alembic_downgrade(node: NodeInfo, revision: str) -> None:
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", revision],
        cwd=_APP_DIR,
        env=_node_env(node),
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"alembic downgrade {revision} failed on {node.name}: {res.stderr or res.stdout}"
        )


def run_sync_allow_fail(
    node: NodeInfo,
    args: list[str],
    extra_env: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/sync.py", *args],
        cwd=_APP_DIR,
        env=_node_env(node, extra_env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_sync(
    node: NodeInfo,
    args: list[str],
    extra_env: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        [sys.executable, "scripts/sync.py", *args],
        cwd=_APP_DIR,
        env=_node_env(node, extra_env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"sync.py {' '.join(args)} failed on {node.name} (rc={res.returncode}):\n"
            f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
        )
    return res


def run_bootstrap(node: NodeInfo, timeout: int = 120) -> str:
    """Run ``sync.py --bootstrap`` and stop gracefully once daemon loop starts.

    In ``api/scripts/sync.py``, ``--bootstrap`` is mutually exclusive with
    ``--once`` and falls through into ``run_daemon()``, so we watch for
    ``bootstrap_done`` / ``sync_daemon_start`` and send SIGTERM.
    """
    proc = subprocess.Popen(
        [sys.executable, "scripts/sync.py", "--bootstrap"],
        cwd=_APP_DIR,
        env=_node_env(node),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    lines: list[str] = []
    deadline = time.monotonic() + timeout
    bootstrapped = False
    try:
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            lines.append(line.rstrip())
            if "bootstrap_done" in line or "sync_daemon_start" in line:
                bootstrapped = True
                proc.send_signal(signal.SIGTERM)
                break
        rc = proc.wait(timeout=15)
    except Exception:
        proc.kill()
        proc.wait()
        raise

    output = "\n".join(lines)
    if not bootstrapped or rc not in (0, -signal.SIGTERM):
        raise RuntimeError(
            f"sync.py --bootstrap failed on {node.name} (rc={rc}):\n{output}"
        )
    return output


def run_dump_cc0(primary: NodeInfo) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        [
            sys.executable,
            "scripts/dump_cc0.py",
            "--snapshots-root",
            SNAPSHOTS_ROOT,
        ],
        cwd=_APP_DIR,
        env=_node_env(primary, {"SNAPSHOT_BASE_URL": SNAPSHOT_BASE_URL}),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"dump_cc0.py failed (rc={res.returncode}):\n"
            f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
        )
    return res


def get_sql_counts(ctx: QaContext, node_name: str) -> dict[str, int]:
    """Query exact non-rejected SQL row counts and sequence cursor for a node."""
    with ctx.sessions[node_name]() as db:
        discs = (
            db.query(func.count(Disc.id))
            .filter(Disc.status != "rejected")
            .scalar()
            or 0
        )
        titles = (
            db.query(func.count(DiscTitle.id))
            .join(Disc, DiscTitle.disc_id == Disc.id)
            .filter(Disc.status != "rejected")
            .scalar()
            or 0
        )
        chapters = (
            db.query(func.count(DiscChapter.id))
            .join(DiscTitle, DiscChapter.disc_title_id == DiscTitle.id)
            .join(Disc, DiscTitle.disc_id == Disc.id)
            .filter(Disc.status != "rejected")
            .scalar()
            or 0
        )
        sets = db.query(func.count(DiscSet.id)).scalar() or 0
        if node_name == "primary":
            row = db.query(GlobalSeq).filter(GlobalSeq.id == 1).first()
            last_seq = int(row.current_seq) if row else 0
        else:
            row = db.query(SyncState).filter(SyncState.key == "last_seq").first()
            last_seq = int(row.value) if row else 0
        return {
            "discs": int(discs),
            "titles": int(titles),
            "chapters": int(chapters),
            "sets": int(sets),
            "last_seq": last_seq,
        }


def seed_user(
    ctx: QaContext,
    node_name: str,
    username: str,
    email: str,
    role: str,
) -> tuple[uuid.UUID, str]:
    """Idempotently seed a user on *node_name* and mint a JWT bearer token."""
    with ctx.sessions[node_name]() as db:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(
                username=username,
                email=email,
                display_name=username,
                email_verified=True,
                role=role,
                created_at=datetime.now(timezone.utc) - timedelta(hours=48),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        user_id = user.id
    token = create_access_token(user_id)
    return user_id, token


def submit_disc(
    client: httpx.Client,
    node: NodeInfo,
    token: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    resp = client.post(
        f"{node.api_url}/v1/disc",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"POST {node.api_url}/v1/disc failed ({resp.status_code}): {resp.text}"
        )
    return resp.json()


def make_movie_payload(
    fp: str,
    title: str,
    year: int,
    tmdb_id: int,
    fmt: str = "bluray",
    region: str = "A",
    chapters: int = 3,
    aliases: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "fingerprint": fp,
        "fingerprint_aliases": aliases or [],
        "format": fmt,
        "region_code": region,
        "upc": f"012345{tmdb_id % 100000:05d}",
        "disc_label": title.upper().replace(" ", "_")[:32],
        "aspect_ratio": "16:9",
        "disc_number": 1,
        "total_discs": 1,
        "release": {
            "title": title,
            "year": year,
            "content_type": "movie",
            "tmdb_id": tmdb_id,
            "imdb_id": f"tt{tmdb_id:07d}",
            "original_language": "en",
        },
        "titles": [
            {
                "title_index": 0,
                "title_type": "movie",
                "duration_secs": 5400,
                "chapter_count": chapters,
                "is_main_feature": True,
                "display_name": "Main Feature",
                "audio_tracks": [
                    {
                        "track_index": 0,
                        "language_code": "eng",
                        "codec": "dts-hd",
                        "channels": 6,
                        "is_default": True,
                    },
                    {
                        "track_index": 1,
                        "language_code": "spa",
                        "codec": "ac3",
                        "channels": 6,
                        "is_default": False,
                    },
                ],
                "subtitle_tracks": [
                    {
                        "track_index": 0,
                        "language_code": "eng",
                        "codec": "pgs",
                        "is_default": False,
                    }
                ],
                "chapters": [
                    {
                        "chapter_index": idx,
                        "name": f"Chapter {idx}",
                        "start_time_secs": (idx - 1) * 600,
                    }
                    for idx in range(1, chapters + 1)
                ],
            }
        ],
    }


def make_tv_disc_payload(
    fp: str,
    series_title: str,
    year: int,
    tmdb_id: int,
    disc_number: int,
    total_discs: int,
    episodes: list[tuple[int, int, str]],
    disc_set_id: str | None = None,
    disc_side: int | None = None,
    aspect_ratio: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "fingerprint": fp,
        "format": "bluray",
        "region_code": "A",
        "disc_label": f"{series_title[:16].upper()}_D{disc_number}",
        "edition_name": "Season 1 Collector's Edition",
        "disc_number": disc_number,
        "total_discs": total_discs,
        "release": {
            "title": series_title,
            "year": year,
            "content_type": "tv",
            "tmdb_id": tmdb_id,
            "original_language": "en",
        },
        "titles": [
            {
                "title_index": idx,
                "title_type": "episode",
                "duration_secs": 2700,
                "chapter_count": 2,
                "is_main_feature": idx == 0,
                "display_name": f"S{season:02d}E{ep:02d} - {ep_name}",
                "season_number": season,
                "episode_number": ep,
                "episode_name": ep_name,
                "tmdb_episode_id": tmdb_id * 100 + ep,
                "audio_tracks": [
                    {
                        "track_index": 0,
                        "language_code": "eng",
                        "codec": "ac3",
                        "channels": 6,
                        "is_default": True,
                    }
                ],
                "chapters": [
                    {"chapter_index": 1, "name": "Intro", "start_time_secs": 0},
                    {"chapter_index": 2, "name": "Act 1", "start_time_secs": 180},
                ],
            }
            for idx, (season, ep, ep_name) in enumerate(episodes)
        ],
    }
    if disc_set_id is not None:
        payload["disc_set_id"] = disc_set_id
    if disc_side is not None:
        payload["disc_side"] = disc_side
    if aspect_ratio is not None:
        payload["aspect_ratio"] = aspect_ratio
    return payload


# ---------------------------------------------------------------------------
# 8 QA Scenarios
# ---------------------------------------------------------------------------

def scenario_1_boot_and_schema(ctx: QaContext) -> str:
    """Wait for all 10 /health == 200, run alembic upgrade head, seed users & JWTs."""
    deadline = time.monotonic() + 90.0
    pending = {n.name for n in NODES}
    while pending and time.monotonic() < deadline:
        for name in list(pending):
            node = NODE_MAP[name]
            try:
                r = ctx.http.get(f"{node.api_url}/health", timeout=3.0)
                if r.status_code == 200 and r.json().get("status") == "ok":
                    pending.remove(name)
            except httpx.HTTPError:
                pass
        if pending:
            time.sleep(1.0)
    if pending:
        raise RuntimeError(f"Timed out waiting for /health on: {sorted(pending)}")

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(run_alembic_upgrade, n): n.name for n in NODES}
        for fut in as_completed(futs):
            fut.result()

    # Seed primary users (admin + per-node sync/contributor accounts to avoid 20/min write cap)
    _, ctx.tokens["primary_admin"] = seed_user(
        ctx, "primary", "qa-admin", "qa-admin@ovid.local", "admin"
    )
    _, ctx.tokens["primary_contrib"] = seed_user(
        ctx, "primary", "qa-contrib-primary", "qa-contrib-primary@ovid.local", "contributor"
    )
    _, ctx.tokens["primary_chaos_contrib"] = seed_user(
        ctx, "primary", "qa-chaos-primary", "qa-chaos-primary@ovid.local", "contributor"
    )
    for fed in ("fed-1", "fed-2", "fed-3"):
        _, ctx.tokens[f"{fed}_sync"] = seed_user(
            ctx, "primary", f"qa-sync-{fed}", f"qa-sync-{fed}@ovid.local", "contributor"
        )
        _, ctx.tokens[f"{fed}_admin"] = seed_user(
            ctx, fed, f"qa-admin-{fed}", f"qa-admin-{fed}@ovid.local", "admin"
        )
        _, ctx.tokens[f"{fed}_contrib"] = seed_user(
            ctx, fed, f"qa-contrib-{fed}", f"qa-contrib-{fed}@ovid.local", "contributor"
        )

    # Smoke-check admin JWT on fed-1..3 federation endpoint
    for fed in ("fed-1", "fed-2", "fed-3"):
        r = ctx.http.get(
            f"{NODE_MAP[fed].api_url}/v1/federation/outbox",
            headers={"Authorization": f"Bearer {ctx.tokens[f'{fed}_admin']}"},
        )
        assert r.status_code == 200, f"{fed} /v1/federation/outbox returned {r.status_code}"

    return "10/10 /health OK, 10/10 alembic upgraded, users & JWTs minted"


def scenario_2_direct_delta_fanout(ctx: QaContext) -> str:
    """Submit 5 diverse discs on primary, sync mirror-1..3, verify SQL & API parity."""
    primary = NODE_MAP["primary"]
    tok = ctx.tokens["primary_contrib"]

    d1 = make_movie_payload(
        "bdmv1-qa-s2-001", "QA Inception", 2010, 27205, fmt="bluray", chapters=4,
        aliases=["iso1-qa-s2-001"],
    )
    d2 = make_movie_payload(
        "dvdread1-qa-s2-002", "QA Spirited Away", 2001, 129, fmt="dvd", region="1", chapters=3,
    )
    d3 = make_tv_disc_payload(
        "bdmv1-qa-s2-003", "QA Star Trek", 1966, 253, disc_number=1, total_discs=2,
        episodes=[(1, 1, "The Man Trap"), (1, 2, "Charlie X")],
    )
    for payload in (d1, d2, d3):
        submit_disc(ctx.http, primary, tok, payload)

    # Fetch disc_set_id created implicitly by d3
    r_d3 = ctx.http.get(
        f"{primary.api_url}/v1/disc/bdmv1-qa-s2-003",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert r_d3.status_code == 200, f"GET d3 failed: {r_d3.text}"
    disc_set_id = r_d3.json()["disc_set"]["id"]

    d4 = make_tv_disc_payload(
        "bdmv1-qa-s2-004", "QA Star Trek", 1966, 253, disc_number=2, total_discs=2,
        episodes=[(1, 3, "Where No Man Has Gone Before"), (1, 4, "The Naked Time")],
        disc_set_id=disc_set_id,
    )
    d5 = make_movie_payload(
        "uhd1-qa-s2-005", "QA Dune", 2021, 438631, fmt="uhd", region="FREE", chapters=5,
    )
    submit_disc(ctx.http, primary, tok, d4)
    submit_disc(ctx.http, primary, tok, d5)

    for m in ("mirror-1", "mirror-2", "mirror-3"):
        run_sync(NODE_MAP[m], ["--once"])

    p_counts = get_sql_counts(ctx, "primary")
    assert p_counts["discs"] == 5, f"Expected 5 discs on primary, got {p_counts}"
    assert p_counts["sets"] == 1, f"Expected 1 disc_set on primary, got {p_counts}"

    for m in ("mirror-1", "mirror-2", "mirror-3"):
        m_counts = get_sql_counts(ctx, m)
        assert m_counts == p_counts, f"SQL parity mismatch on {m}: {m_counts} != {p_counts}"
        for fp in ("bdmv1-qa-s2-001", "bdmv1-qa-s2-003", "bdmv1-qa-s2-004", "uhd1-qa-s2-005"):
            rp = ctx.http.get(f"{primary.api_url}/v1/disc/{fp}")
            rm = ctx.http.get(f"{NODE_MAP[m].api_url}/v1/disc/{fp}")
            assert rp.status_code == 200 and rm.status_code == 200
            assert rp.json()["release"]["title"] == rm.json()["release"]["title"]
            assert rp.json()["disc_number"] == rm.json()["disc_number"]

    return (
        f"5 discs (movies + 2-disc TV set) synced to mirror-1..3; "
        f"parity={p_counts}"
    )


def scenario_3_snapshot_and_bootstrap(ctx: QaContext) -> str:
    """Dump CC0 snapshot, verify HTTP + sha256, bootstrap mirror-4..5, then delta catch-up."""
    primary = NODE_MAP["primary"]
    run_dump_cc0(primary)

    snap_resp = ctx.http.get(f"{primary.api_url}/v1/sync/snapshot")
    assert snap_resp.status_code == 200, f"/v1/sync/snapshot failed: {snap_resp.text}"
    meta = snap_resp.json()
    assert meta["url"].startswith(SNAPSHOT_BASE_URL), f"Unexpected url: {meta['url']}"
    assert meta["record_count"] == 5, f"Expected 5 records in snapshot, got {meta}"

    gz_resp = ctx.http.get(meta["url"])
    assert gz_resp.status_code == 200, f"Snapshot download failed: {gz_resp.status_code}"
    sha_resp = ctx.http.get(f"{meta['url']}.sha256")
    assert sha_resp.status_code == 200, f".sha256 download failed: {sha_resp.status_code}"

    actual_sha = hashlib.sha256(gz_resp.content).hexdigest()
    assert actual_sha == meta["sha256"], f"SHA-256 mismatch: {actual_sha} != {meta['sha256']}"
    assert actual_sha in sha_resp.text, f"Digest missing from .sha256 sidecar"

    for m in ("mirror-4", "mirror-5"):
        run_bootstrap(NODE_MAP[m])
        m_counts = get_sql_counts(ctx, m)
        assert m_counts["discs"] == 5, f"Bootstrap count mismatch on {m}: {m_counts}"

    # Submit 2 more discs on primary, then delta-sync mirror-4 & mirror-5
    tok = ctx.tokens["primary_contrib"]
    submit_disc(
        ctx.http, primary, tok,
        make_movie_payload("bdmv1-qa-s3-006", "QA Interstellar", 2014, 157336, chapters=3),
    )
    submit_disc(
        ctx.http, primary, tok,
        make_movie_payload("bdmv1-qa-s3-007", "QA Arrival", 2016, 329865, chapters=2),
    )

    for m in ("mirror-4", "mirror-5"):
        run_sync(NODE_MAP[m], ["--once"])

    p_counts = get_sql_counts(ctx, "primary")
    assert p_counts["discs"] == 7, f"Expected 7 discs on primary, got {p_counts}"
    for m in ("mirror-4", "mirror-5"):
        m_counts = get_sql_counts(ctx, m)
        assert m_counts == p_counts, f"Post-bootstrap delta mismatch on {m}: {m_counts} != {p_counts}"

    return (
        f"Snapshot seq={meta['snapshot_seq']} ({meta['size_bytes']}B, sha256 OK) "
        f"bootstrapped mirror-4..5 + 2 delta discs -> 7/7 parity"
    )


def scenario_4_federated_push_pull(ctx: QaContext) -> str:
    """Submit on fed-1..3, verify outbox pending, push+pull, verify 9-node convergence."""
    fed_discs = {
        "fed-1": make_movie_payload("bdmv1-qa-s4-fed1", "QA Fed1 Film", 2018, 500001, chapters=2),
        "fed-2": make_movie_payload("bdmv1-qa-s4-fed2", "QA Fed2 Film", 2019, 500002, chapters=2),
        "fed-3": make_movie_payload("bdmv1-qa-s4-fed3", "QA Fed3 Film", 2020, 500003, chapters=2),
    }

    for fed, payload in fed_discs.items():
        submit_disc(ctx.http, NODE_MAP[fed], ctx.tokens[f"{fed}_contrib"], payload)
        with ctx.sessions[fed]() as db:
            pending = (
                db.query(FederationOutbox)
                .filter(
                    FederationOutbox.fingerprint == payload["fingerprint"],
                    FederationOutbox.status == "pending",
                )
                .count()
            )
            assert pending == 1, f"{fed} outbox did not queue pending for {payload['fingerprint']}"

    # Push from fed-1..3 to primary
    for fed in ("fed-1", "fed-2", "fed-3"):
        run_sync(NODE_MAP[fed], ["--once"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{fed}_sync"]})
        with ctx.sessions[fed]() as db:
            synced = (
                db.query(FederationOutbox)
                .filter(
                    FederationOutbox.fingerprint == fed_discs[fed]["fingerprint"],
                    FederationOutbox.status == "synced",
                )
                .count()
            )
            assert synced == 1, f"{fed} outbox did not transition to synced"

    # Pull across all 8 directly connected downstream nodes
    for name in ("fed-1", "fed-2", "fed-3", "mirror-1", "mirror-2", "mirror-3", "mirror-4", "mirror-5"):
        extra = {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{name}_sync"]} if name.startswith("fed-") else None
        run_sync(NODE_MAP[name], ["--once"], extra)

    p_counts = get_sql_counts(ctx, "primary")
    assert p_counts["discs"] == 10, f"Expected 10 discs on primary, got {p_counts}"
    for name in ("fed-1", "fed-2", "fed-3", "mirror-1", "mirror-2", "mirror-3", "mirror-4", "mirror-5"):
        c = get_sql_counts(ctx, name)
        assert c == p_counts, f"Convergence mismatch on {name}: {c} != {p_counts}"

    return f"3 federated discs pushed & converged across all 9 direct nodes ({p_counts['discs']} discs)"


def scenario_5_conflict_canonical_wins(ctx: QaContext) -> str:
    """fed-2 pushes & primary verifies; fed-3 pushes conflicting edit -> conflict + canonical wins."""
    fp = "bdmv1-qa-s5-conflict"
    primary = NODE_MAP["primary"]
    fed2 = NODE_MAP["fed-2"]
    fed3 = NODE_MAP["fed-3"]

    canonical_payload = make_movie_payload(
        fp, "QA Canonical Truth", 2022, 880001, chapters=2
    )
    submit_disc(ctx.http, fed2, ctx.tokens["fed-2_contrib"], canonical_payload)
    run_sync(fed2, ["--once"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-2_sync"]})

    # Admin on primary submits matching structural payload -> auto-verifies disc
    verify_resp = submit_disc(ctx.http, primary, ctx.tokens["primary_admin"], canonical_payload)
    assert verify_resp["status"] == "verified", f"Expected verified on primary, got {verify_resp}"

    # On fed-3 (which has NOT pulled fp yet), submit conflicting metadata for same fp
    conflict_payload = make_movie_payload(
        fp, "QA Conflicting Edit", 2023, 880002, chapters=2
    )
    submit_disc(ctx.http, fed3, ctx.tokens["fed-3_contrib"], conflict_payload)

    # Push fed-3 using fed-2's upstream token (same upstream submitter -> 409 -> outbox=conflict)
    run_sync(fed3, ["--push-only"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-2_sync"]})

    outbox_resp = ctx.http.get(
        f"{fed3.api_url}/v1/federation/outbox",
        params={"status": "conflict"},
        headers={"Authorization": f"Bearer {ctx.tokens['fed-3_admin']}"},
    )
    assert outbox_resp.status_code == 200, f"GET /v1/federation/outbox failed: {outbox_resp.text}"
    items = [i for i in outbox_resp.json()["items"] if i["fingerprint"] == fp]
    assert len(items) == 1, f"Expected 1 conflict item for {fp}, got {items}"
    item_id = items[0]["id"]

    # Pull on fed-3 -> local catalog adopts canonical verified disc
    run_sync(fed3, ["--once"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-3_sync"]})
    disc_resp = ctx.http.get(
        f"{fed3.api_url}/v1/disc/{fp}",
        headers={"Authorization": f"Bearer {ctx.tokens['fed-3_admin']}"},
    )
    assert disc_resp.status_code == 200
    disc_data = disc_resp.json()
    assert disc_data["status"] == "verified", f"Expected canonical verified, got {disc_data['status']}"
    with ctx.sessions["fed-3"]() as db:
        fed3_disc = db.query(Disc).filter(Disc.fingerprint == fp).one()
        assert fed3_disc.status == "verified"
        rel_titles = {r.title for r in fed3_disc.releases}
        assert "QA Canonical Truth" in rel_titles, (
            f"Canonical release missing on fed-3 after pull: {rel_titles}"
        )

    # Test /retry -> pending -> re-push -> conflict -> /dismiss -> dismissed
    retry_resp = ctx.http.post(
        f"{fed3.api_url}/v1/federation/outbox/{item_id}/retry",
        headers={"Authorization": f"Bearer {ctx.tokens['fed-3_admin']}"},
    )
    assert retry_resp.status_code == 200 and retry_resp.json()["status"] == "pending"

    run_sync(fed3, ["--push-only"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-2_sync"]})
    dismiss_resp = ctx.http.post(
        f"{fed3.api_url}/v1/federation/outbox/{item_id}/dismiss",
        headers={"Authorization": f"Bearer {ctx.tokens['fed-3_admin']}"},
    )
    assert dismiss_resp.status_code == 200 and dismiss_resp.json()["status"] == "dismissed"

    return "Conflict detected (409 -> conflict), canonical adopted on pull, /outbox /retry /dismiss OK"


def scenario_6_auth_failure_and_idempotency(ctx: QaContext) -> str:
    """Invalid SYNC_UPSTREAM_TOKEN keeps outbox pending; valid token converges with 0 duplicates."""
    fp = "bdmv1-qa-s6-auth"
    fed1 = NODE_MAP["fed-1"]
    payload = make_movie_payload(fp, "QA Auth Recovery", 2021, 770001, chapters=2)
    submit_disc(ctx.http, fed1, ctx.tokens["fed-1_contrib"], payload)

    # Push with invalid token -> 401 -> stays pending
    run_sync(fed1, ["--push-only"], {"SYNC_UPSTREAM_TOKEN": "invalid-bearer-token-qa"})
    with ctx.sessions["fed-1"]() as db:
        item = (
            db.query(FederationOutbox)
            .filter(FederationOutbox.fingerprint == fp)
            .one()
        )
        assert item.status == "pending", f"Expected pending after 401, got {item.status}"
        assert item.upstream_status_code == 401, f"Expected 401, got {item.upstream_status_code}"

    # Re-run with valid token -> synced, zero duplicates on primary
    run_sync(fed1, ["--push-only"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-1_sync"]})
    run_sync(fed1, ["--once"], {"SYNC_UPSTREAM_TOKEN": ctx.tokens["fed-1_sync"]})

    with ctx.sessions["fed-1"]() as db:
        item = (
            db.query(FederationOutbox)
            .filter(FederationOutbox.fingerprint == fp)
            .one()
        )
        assert item.status == "synced", f"Expected synced, got {item.status}"

    with ctx.sessions["primary"]() as db:
        count = db.query(Disc).filter(Disc.fingerprint == fp).count()
        assert count == 1, f"Expected 1 row for {fp} on primary, got {count}"

    return "401 kept outbox pending; valid retry synced cleanly with 0 duplicates"


def scenario_7_tier2_cascade(ctx: QaContext) -> str:
    """Sync mirror-1 first, then run cascade-1 against mirror-1 and assert full parity."""
    run_sync(NODE_MAP["mirror-1"], ["--once"])
    cascade = NODE_MAP["cascade-1"]
    run_sync(cascade, ["--once"])

    m1_head = ctx.http.get(f"{NODE_MAP['mirror-1'].api_url}/v1/sync/head").json()
    m1_counts = get_sql_counts(ctx, "mirror-1")
    c_counts = get_sql_counts(ctx, "cascade-1")
    with ctx.sessions["cascade-1"]() as db:
        streak_row = (
            db.query(SyncState)
            .filter(SyncState.key == "parity_mismatch_streak")
            .first()
        )
        streak = streak_row.value if streak_row else "0"

    assert m1_head["seq"] > 0, f"mirror-1 head seq should be > 0, got {m1_head['seq']}"
    assert c_counts == m1_counts, (
        f"cascade-1 SQL parity mismatch against mirror-1: {c_counts} != {m1_counts}"
    )
    assert c_counts["last_seq"] == m1_head["seq"], (
        f"cascade-1 last_seq {c_counts['last_seq']} != mirror-1 head.seq {m1_head['seq']}"
    )
    assert streak == "0", f"cascade-1 parity_mismatch_streak={streak}, expected '0'"

    return (
        f"cascade-1 received all {c_counts['discs']} discs from mirror-1 "
        f"(head.seq={m1_head['seq']}, parity_mismatch_streak={streak})"
    )


def scenario_8_concurrent_scale_and_matrix(ctx: QaContext) -> str:
    """Submit 20 discs concurrently across primary + fed-1..3, parallel sync, print 10-node matrix."""
    write_targets = [
        ("primary", ctx.tokens["primary_contrib"]),
        ("fed-1", ctx.tokens["fed-1_contrib"]),
        ("fed-2", ctx.tokens["fed-2_contrib"]),
        ("fed-3", ctx.tokens["fed-3_contrib"]),
    ]

    def _submit_one(idx: int) -> str:
        node_name, tok = write_targets[idx % 4]
        fp = f"bdmv1-qa-s8-{idx:03d}"
        payload = make_movie_payload(
            fp, f"QA Burst Movie {idx:03d}", 2024, 900000 + idx, chapters=2
        )
        with httpx.Client(timeout=httpx.Timeout(30.0, read=60.0)) as c:
            submit_disc(c, NODE_MAP[node_name], tok, payload)
        return fp

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_submit_one, i) for i in range(20)]
        for fut in as_completed(futs):
            fut.result()

    # Phase A: parallel push+pull on fed-1..3
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [
            pool.submit(
                run_sync,
                NODE_MAP[fed],
                ["--once"],
                {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{fed}_sync"]},
            )
            for fed in ("fed-1", "fed-2", "fed-3")
        ]
        for fut in as_completed(futs):
            fut.result()

    # Phase B1: parallel pull across Tier-1 downstream nodes
    tier1_downstream = [n.name for n in NODES if n.name not in ("primary", "cascade-1")]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [
            pool.submit(
                run_sync,
                NODE_MAP[name],
                ["--once"],
                {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{name}_sync"]}
                if name.startswith("fed-")
                else None,
            )
            for name in tier1_downstream
        ]
        for fut in as_completed(futs):
            fut.result()

    # Phase B2: pull on cascade-1 AFTER mirror-1 has finished converging
    run_sync(NODE_MAP["cascade-1"], ["--once"])

    wall_s = time.monotonic() - t0
    p_counts = _print_and_assert_parity_matrix(ctx)
    return (
        f"20 concurrent discs converged across 10/10 SQL servers in {wall_s:.2f}s "
        f"(total={p_counts['discs']} discs)"
    )


def _sync_cluster_round(ctx: QaContext) -> None:
    """Run one full Tier-1 push/pull + Tier-2 cascade sync across all 9 downstream nodes."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [
            pool.submit(
                run_sync,
                NODE_MAP[fed],
                ["--once"],
                {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{fed}_sync"]},
            )
            for fed in ("fed-1", "fed-2", "fed-3")
        ]
        for fut in as_completed(futs):
            fut.result()

    tier1_downstream = [n.name for n in NODES if n.name not in ("primary", "cascade-1")]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [
            pool.submit(
                run_sync,
                NODE_MAP[name],
                ["--once"],
                {"SYNC_UPSTREAM_TOKEN": ctx.tokens[f"{name}_sync"]}
                if name.startswith("fed-")
                else None,
            )
            for name in tier1_downstream
        ]
        for fut in as_completed(futs):
            fut.result()

    run_sync(NODE_MAP["cascade-1"], ["--once"])


def _print_and_assert_parity_matrix(ctx: QaContext) -> dict[str, int]:
    """Print the 10-server SQL parity matrix and assert 9/9 downstream PARITY_OK."""
    p_counts = get_sql_counts(ctx, "primary")
    header = (
        f"{'Node':<12} {'Mode':<12} {'Discs':>6} {'Titles':>7} "
        f"{'Chapters':>9} {'Sets':>5} {'Last Seq':>9}  {'Status'}"
    )
    print("\n" + "=" * len(header))
    print("10-SERVER PARITY MATRIX")
    print("=" * len(header))
    print(header)
    print("-" * len(header))

    all_downstream_ok = True
    for node in NODES:
        c = get_sql_counts(ctx, node.name)
        if node.name == "primary":
            status = "CANONICAL"
        elif c == p_counts:
            status = "PARITY_OK"
        else:
            status = "DRIFT"
            all_downstream_ok = False
        print(
            f"{node.name:<12} {node.mode:<12} {c['discs']:>6} {c['titles']:>7} "
            f"{c['chapters']:>9} {c['sets']:>5} {c['last_seq']:>9}  {status}"
        )
    print("=" * len(header) + "\n")

    assert all_downstream_ok, "One or more downstream nodes failed parity check!"
    return p_counts


def scenario_9_soak_and_mutation_chaos(ctx: QaContext) -> str:
    """3-iteration soak: submit across primary+fed-1..3, mutate primary disc, sync twice, assert 10/10."""
    write_targets = [
        ("primary", ctx.tokens["primary_chaos_contrib"]),
        ("fed-1", ctx.tokens["fed-1_contrib"]),
        ("fed-2", ctx.tokens["fed-2_contrib"]),
        ("fed-3", ctx.tokens["fed-3_contrib"]),
    ]
    run_tag = ctx.chaos_iter

    for it in range(1, 4):
        for idx, (node_name, tok) in enumerate(write_targets):
            fp = f"bdmv1-qa-s9-r{run_tag}-i{it}-{idx}"
            payload = make_movie_payload(
                fp,
                f"QA Soak R{run_tag} I{it} {node_name}",
                2024,
                920000 + run_tag * 100 + it * 10 + idx,
                chapters=2,
            )
            submit_disc(ctx.http, NODE_MAP[node_name], tok, payload)

        # Mutate an existing disc's metadata & chapter on primary and bump seq_num
        expected_label = f"QA_INCEPTION_R{run_tag}_I{it}"
        expected_chapter = f"Chapter 1 R{run_tag} I{it}"
        with ctx.sessions["primary"]() as db:
            target = db.query(Disc).filter(Disc.fingerprint == "bdmv1-qa-s2-001").one()
            target.disc_label = expected_label
            if target.titles and target.titles[0].chapters:
                target.titles[0].chapters[0].name = expected_chapter
            target.seq_num = next_seq(db)
            db.commit()

        # Run Tier-1 + Tier-2 sync TWICE to prove idempotency
        _sync_cluster_round(ctx)
        _sync_cluster_round(ctx)

        p_counts = get_sql_counts(ctx, "primary")
        for node in NODES:
            if node.name == "primary":
                continue
            n_counts = get_sql_counts(ctx, node.name)
            assert n_counts == p_counts, (
                f"Soak iter {it} parity mismatch on {node.name}: {n_counts} != {p_counts}"
            )

        with ctx.sessions["cascade-1"]() as db:
            cascaded = db.query(Disc).filter(Disc.fingerprint == "bdmv1-qa-s2-001").one()
            assert cascaded.disc_label == expected_label, (
                f"Expected mutated label {expected_label!r} on cascade-1, got {cascaded.disc_label!r}"
            )
            assert cascaded.titles[0].chapters[0].name == expected_chapter, (
                f"Expected mutated chapter {expected_chapter!r} on cascade-1"
            )

    final_counts = get_sql_counts(ctx, "primary")
    return (
        f"3 soak+mutation iterations synced twice idempotently; "
        f"10/10 SQL parity verified each iteration (discs={final_counts['discs']})"
    )


def scenario_10_schema_skew_guard(ctx: QaContext) -> str:
    """Downgrade mirror-5 to 900000000012, verify sync refuses without corruption, upgrade & catch up."""
    mirror5 = NODE_MAP["mirror-5"]
    primary = NODE_MAP["primary"]
    fp = f"bdmv1-qa-s10-tv-{ctx.chaos_iter}"

    run_alembic_downgrade(mirror5, "900000000012")
    try:
        pre_counts = get_sql_counts(ctx, "mirror-5")

        payload = make_tv_disc_payload(
            fp,
            "QA Schema Skew Series",
            2024,
            910000 + ctx.chaos_iter,
            disc_number=1,
            total_discs=1,
            episodes=[(1, 1, "Pilot Skew"), (1, 2, "Second Skew")],
            disc_side=1,
            aspect_ratio="16:9",
        )
        submit_disc(ctx.http, primary, ctx.tokens["primary_chaos_contrib"], payload)

        res = run_sync_allow_fail(mirror5, ["--once"])
        combined = f"{res.stdout}\n{res.stderr}"
        assert res.returncode != 0, (
            f"Expected non-zero exit on schema-skewed mirror-5, got rc=0:\n{combined}"
        )
        assert (
            "sync_refused_local_schema_mismatch" in combined
            or "SchemaVersionError" in combined
        ), f"Expected schema mismatch error in output, got:\n{combined}"

        post_fail_counts = get_sql_counts(ctx, "mirror-5")
        assert post_fail_counts["last_seq"] == pre_counts["last_seq"], (
            f"mirror-5 last_seq advanced during refused sync: "
            f"{post_fail_counts['last_seq']} != {pre_counts['last_seq']}"
        )
        assert post_fail_counts["discs"] == pre_counts["discs"], (
            f"mirror-5 disc count changed during refused sync: "
            f"{post_fail_counts['discs']} != {pre_counts['discs']}"
        )
    finally:
        run_alembic_upgrade(mirror5)

    run_sync(mirror5, ["--once"])
    p_counts = get_sql_counts(ctx, "primary")
    m5_counts = get_sql_counts(ctx, "mirror-5")
    assert m5_counts == p_counts, (
        f"mirror-5 post-upgrade parity mismatch: {m5_counts} != {p_counts}"
    )

    with ctx.sessions["mirror-5"]() as db:
        disc = db.query(Disc).filter(Disc.fingerprint == fp).one()
        assert disc.disc_side == 1, f"Expected disc_side=1, got {disc.disc_side}"
        assert disc.aspect_ratio == "16:9", (
            f"Expected aspect_ratio='16:9', got {disc.aspect_ratio}"
        )
        ep_names = {t.episode_name for t in disc.titles}
        assert ep_names == {"Pilot Skew", "Second Skew"}, (
            f"Unexpected episode names on mirror-5: {ep_names}"
        )

    return (
        "Downgraded mirror-5 refused sync cleanly (0 corruption), "
        "upgraded to head and caught up to PARITY_OK with disc_side=1, 16:9, and TV episodes"
    )


def scenario_11_upstream_seq_regression_freeze(ctx: QaContext) -> str:
    """Bump mirror-3 last_seq past primary, verify freeze, diff refusal, and --unfreeze recovery."""
    mirror3 = NODE_MAP["mirror-3"]
    primary = NODE_MAP["primary"]

    # Ensure mirror-3 is caught up before testing regression
    run_sync(mirror3, ["--once"])
    pre_counts = get_sql_counts(ctx, "mirror-3")
    pre_last_seq = pre_counts["last_seq"]
    primary_seq = get_sql_counts(ctx, "primary")["last_seq"]

    with ctx.sessions["mirror-3"]() as db:
        row = db.query(SyncState).filter(SyncState.key == "last_seq").first()
        assert row is not None, "mirror-3 missing last_seq row"
        row.value = str(primary_seq + 100)
        db.commit()

    run_sync(mirror3, ["--once"])
    with ctx.sessions["mirror-3"]() as db:
        frozen_row = db.query(SyncState).filter(SyncState.key == "frozen_reason").first()
        assert frozen_row is not None and "upstream seq regression" in frozen_row.value, (
            f"Expected upstream seq regression freeze, got {frozen_row.value if frozen_row else None!r}"
        )

    fp = f"bdmv1-qa-s11-{ctx.chaos_iter}"
    submit_disc(
        ctx.http,
        primary,
        ctx.tokens["primary_chaos_contrib"],
        make_movie_payload(fp, f"QA Seq Reg {ctx.chaos_iter}", 2024, 930000 + ctx.chaos_iter, chapters=2),
    )

    run_sync(mirror3, ["--once"])
    with ctx.sessions["mirror-3"]() as db:
        frozen_row = db.query(SyncState).filter(SyncState.key == "frozen_reason").first()
        assert frozen_row is not None, "mirror-3 unexpectedly unfroze"
        assert db.query(Disc).filter(Disc.fingerprint == fp).count() == 0, (
            "Frozen mirror-3 should not have applied new disc"
        )

        seq_row = db.query(SyncState).filter(SyncState.key == "last_seq").one()
        seq_row.value = str(pre_last_seq)
        db.commit()

    run_sync(mirror3, ["--unfreeze"])
    run_sync(mirror3, ["--once"])

    p_counts = get_sql_counts(ctx, "primary")
    m3_counts = get_sql_counts(ctx, "mirror-3")
    assert m3_counts == p_counts, (
        f"mirror-3 recovery parity mismatch: {m3_counts} != {p_counts}"
    )

    return (
        f"mirror-3 froze on upstream seq regression (head={primary_seq} < last_seq={primary_seq + 100}), "
        f"refused diff while frozen, and recovered to PARITY_OK via --unfreeze"
    )


def scenario_12_parity_drift_freeze(ctx: QaContext) -> str:
    """Delete 1 disc on mirror-2, verify 3-strike freeze, diff refusal, and last_seq=0 + --unfreeze heal."""
    mirror2 = NODE_MAP["mirror-2"]
    primary = NODE_MAP["primary"]

    # Catch mirror-2 up first so next 3 cycles hit head_seq == last_seq parity check
    run_sync(mirror2, ["--once"])

    with ctx.sessions["mirror-2"]() as db:
        victim = (
            db.query(Disc)
            .filter(Disc.status != "rejected")
            .order_by(Disc.seq_num.desc())
            .first()
        )
        assert victim is not None, "No disc found on mirror-2 to simulate drift"
        victim_fp = victim.fingerprint
        db.delete(victim)
        db.commit()

    for strike in range(1, 4):
        run_sync(mirror2, ["--once"])
        with ctx.sessions["mirror-2"]() as db:
            frozen_row = db.query(SyncState).filter(SyncState.key == "frozen_reason").first()
            if strike < 3:
                assert frozen_row is None, (
                    f"mirror-2 froze early on strike {strike}: {frozen_row.value}"
                )
            else:
                assert (
                    frozen_row is not None
                    and "parity mismatch 3 consecutive cycles" in frozen_row.value
                ), (
                    f"Expected 3-strike parity freeze, got {frozen_row.value if frozen_row else None!r}"
                )

    fp = f"bdmv1-qa-s12-{ctx.chaos_iter}"
    submit_disc(
        ctx.http,
        primary,
        ctx.tokens["primary_chaos_contrib"],
        make_movie_payload(fp, f"QA Drift {ctx.chaos_iter}", 2024, 940000 + ctx.chaos_iter, chapters=2),
    )

    run_sync(mirror2, ["--once"])
    with ctx.sessions["mirror-2"]() as db:
        assert db.query(Disc).filter(Disc.fingerprint == fp).count() == 0, (
            "Frozen mirror-2 applied diff while frozen"
        )
        seq_row = db.query(SyncState).filter(SyncState.key == "last_seq").one()
        seq_row.value = "0"
        db.commit()

    run_sync(mirror2, ["--unfreeze"])
    run_sync(mirror2, ["--once"])

    p_counts = get_sql_counts(ctx, "primary")
    m2_counts = get_sql_counts(ctx, "mirror-2")
    assert m2_counts == p_counts, (
        f"mirror-2 heal parity mismatch: {m2_counts} != {p_counts}"
    )

    return (
        f"mirror-2 froze on strike 3 after deleting {victim_fp}, refused diff, "
        f"and healed to PARITY_OK via last_seq=0 + --unfreeze"
    )


def scenario_13_concurrent_lock_contention(ctx: QaContext) -> str:
    """Submit 5 discs, launch 3 simultaneous sync.py --once on mirror-4, verify 0 crashes & parity."""
    primary = NODE_MAP["primary"]
    mirror4 = NODE_MAP["mirror-4"]
    fps = [f"bdmv1-qa-s13-{ctx.chaos_iter}-{i:03d}" for i in range(5)]

    for i, fp in enumerate(fps):
        submit_disc(
            ctx.http,
            primary,
            ctx.tokens["primary_chaos_contrib"],
            make_movie_payload(
                fp,
                f"QA Lock Burst {ctx.chaos_iter}-{i}",
                2024,
                950000 + ctx.chaos_iter * 10 + i,
                chapters=2,
            ),
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(run_sync, mirror4, ["--once"]) for _ in range(3)]
        for fut in as_completed(futs):
            res = fut.result()
            assert res.returncode == 0

    run_sync(mirror4, ["--once"])
    p_counts = get_sql_counts(ctx, "primary")
    m4_counts = get_sql_counts(ctx, "mirror-4")
    assert m4_counts == p_counts, (
        f"mirror-4 post-contention parity mismatch: {m4_counts} != {p_counts}"
    )

    with ctx.sessions["mirror-4"]() as db:
        for fp in fps:
            cnt = db.query(Disc).filter(Disc.fingerprint == fp).count()
            assert cnt == 1, f"Expected 1 row for {fp} on mirror-4, got {cnt}"

    return (
        "3 concurrent sync.py --once processes on mirror-4 exited 0 with "
        "advisory lock protection and converged cleanly to PARITY_OK"
    )


def scenario_14_rejection_tombstone_and_final_matrix(ctx: QaContext) -> str:
    """Reject a disc on primary, sync Tier-1 + Tier-2 cascade-1, verify tombstones & 10/10 matrix."""
    target_fp = f"bdmv1-qa-s13-{ctx.chaos_iter}-004"
    with ctx.sessions["primary"]() as db:
        disc = db.query(Disc).filter(Disc.fingerprint == target_fp).one()
        disc.status = "rejected"
        disc.seq_num = next_seq(db)
        db.commit()

    _sync_cluster_round(ctx)

    for node_name in ("mirror-1", "cascade-1"):
        with ctx.sessions[node_name]() as db:
            disc_count = db.query(Disc).filter(Disc.fingerprint == target_fp).count()
            assert disc_count == 0, (
                f"Rejected disc {target_fp} was not hard-deleted on {node_name}"
            )
            tomb_count = (
                db.execute(
                    text("SELECT count(*) FROM sync_tombstones WHERE fingerprint = :fp"),
                    {"fp": target_fp},
                ).scalar()
                or 0
            )
            assert tomb_count == 1, (
                f"Expected 1 sync_tombstones row for {target_fp} on {node_name}, got {tomb_count}"
            )

    p_counts = _print_and_assert_parity_matrix(ctx)
    return (
        f"Rejected {target_fp} hard-deleted & tombstoned on mirror-1 + cascade-1; "
        f"10/10 SQL servers PARITY_OK (non-rejected discs={p_counts['discs']})"
    )


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="10-node live replication QA runner for OVID.")
    parser.add_argument(
        "--iterations",
        type=int,
        default=1,
        help="Number of soak/chaos cycles (Scenarios 9-14) to run after baseline Scenarios 1-8 (default: 1).",
    )
    args = parser.parse_args(argv)
    if args.iterations < 1:
        parser.error("--iterations must be >= 1")

    ctx = QaContext()
    baseline_scenarios = [
        ("1. Boot & Schema Check", scenario_1_boot_and_schema),
        ("2. Primary -> Direct Delta Fan-Out", scenario_2_direct_delta_fanout),
        ("3. CC0 Snapshot & Bootstrap", scenario_3_snapshot_and_bootstrap),
        ("4. Federated Push-Then-Pull", scenario_4_federated_push_pull),
        ("5. Conflict Detection & Canonical-Wins", scenario_5_conflict_canonical_wins),
        ("6. Outage/Auth Recovery & Idempotency", scenario_6_auth_failure_and_idempotency),
        ("7. Tier-2 Cascading Replication", scenario_7_tier2_cascade),
        ("8. Concurrent Burst & 10-Node Matrix", scenario_8_concurrent_scale_and_matrix),
    ]
    chaos_scenarios = [
        ("9. Multi-Iteration Soak & Mutation Chaos", scenario_9_soak_and_mutation_chaos),
        ("10. Schema-Skew Corruption Guard", scenario_10_schema_skew_guard),
        ("11. Upstream Seq Regression Freeze & Recovery", scenario_11_upstream_seq_regression_freeze),
        ("12. Parity Drift Freeze (3-Strike) & Recovery", scenario_12_parity_drift_freeze),
        ("13. Concurrent Sync Lock Contention", scenario_13_concurrent_lock_contention),
        ("14. Tier-2 Rejection Tombstone & Final Matrix", scenario_14_rejection_tombstone_and_final_matrix),
    ]

    results: list[ScenarioResult] = []
    total = len(baseline_scenarios) + args.iterations * len(chaos_scenarios)
    try:
        aborted = False
        for title, fn in baseline_scenarios:
            t0 = time.monotonic()
            print(f"[RUN ] {title} ...", flush=True)
            try:
                detail = fn(ctx)
                dur = time.monotonic() - t0
                results.append(ScenarioResult(title, True, dur, detail))
                print(f"[PASS] {title} ({dur:.2f}s): {detail}", flush=True)
            except Exception as exc:
                dur = time.monotonic() - t0
                results.append(ScenarioResult(title, False, dur, str(exc)))
                print(f"[FAIL] {title} ({dur:.2f}s): {exc}", flush=True)
                if title.startswith("1."):
                    aborted = True
                    break

        if not aborted:
            for iteration in range(1, args.iterations + 1):
                ctx.chaos_iter = iteration
                iter_suffix = f" [iter {iteration}/{args.iterations}]" if args.iterations > 1 else ""
                for base_title, fn in chaos_scenarios:
                    title = f"{base_title}{iter_suffix}"
                    t0 = time.monotonic()
                    print(f"[RUN ] {title} ...", flush=True)
                    try:
                        detail = fn(ctx)
                        dur = time.monotonic() - t0
                        results.append(ScenarioResult(title, True, dur, detail))
                        print(f"[PASS] {title} ({dur:.2f}s): {detail}", flush=True)
                    except Exception as exc:
                        dur = time.monotonic() - t0
                        results.append(ScenarioResult(title, False, dur, str(exc)))
                        print(f"[FAIL] {title} ({dur:.2f}s): {exc}", flush=True)
    finally:
        ctx.close()

    passed = sum(1 for r in results if r.passed)
    print(f"\nQA SUMMARY: {passed}/{total} scenarios passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
