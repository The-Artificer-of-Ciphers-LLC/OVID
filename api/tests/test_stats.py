"""Tests for GET /v1/stats and privacy-preserving lookup counters."""

from __future__ import annotations

from app.models import Disc, DiscRelease, Release


def test_stats_counts_distinct_movies_tv_shows_and_lookup_counters(
    client, db_session, seeded_disc
):
    # Add a second Release row with the same tmdb_id (should deduplicate to 1 movie)
    dup_release = Release(
        title="The Matrix",
        year=1999,
        content_type="movie",
        tmdb_id=603,
    )
    tv_release = Release(
        title="Star Trek: The Next Generation",
        year=1987,
        content_type="tv_series",
        tmdb_id=655,
    )
    orphan_release = Release(
        title="Orphan Release",
        year=2020,
        content_type="movie",
        tmdb_id=999999,
    )
    db_session.add_all([dup_release, tv_release, orphan_release])
    db_session.flush()

    disc2 = Disc(
        fingerprint="bd2-dup-movie-disc",
        format="Blu-ray",
        disc_number=2,
        total_discs=2,
        status="unverified",
    )
    tv_disc = Disc(
        fingerprint="bd2-tng-s5-d1",
        format="Blu-ray",
        disc_number=1,
        total_discs=6,
        status="verified",
    )
    db_session.add_all([disc2, tv_disc])
    db_session.flush()
    db_session.add_all([
        DiscRelease(disc_id=disc2.id, release_id=dup_release.id),
        DiscRelease(disc_id=tv_disc.id, release_id=tv_release.id),
    ])
    db_session.commit()

    # Trigger 1 disc hit, 1 disc miss, 1 UPC miss
    assert client.get(f"/v1/disc/{tv_disc.fingerprint}").status_code == 200
    assert client.get("/v1/disc/dvd1-does-not-exist").status_code == 404
    assert client.get("/v1/disc/upc/000000000000").status_code == 200

    resp = client.get("/v1/stats")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["movies_count"] == 1  # seeded_disc + dup_release deduplicated, orphan excluded
    assert data["tv_shows_count"] == 1
    assert data["specials_count"] == 0
    assert data["total_discs"] == 3
    assert data["disc_lookups"] == 2
    assert data["disc_lookup_hits"] == 1
    assert data["upc_lookups"] == 1
    assert data["total_lookups"] == 3
    assert data["discs_by_format"]["Blu-ray"] == 2
    assert data["discs_by_format"]["DVD"] == 1
