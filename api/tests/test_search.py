"""Tests for GET /v1/search endpoint."""

import uuid

from app.models import Disc, DiscRelease, Release


def _seed_release(db, title="The Matrix", year=1999, content_type="movie", tmdb_id=None):
    """Helper: create a release and return it."""
    rel = Release(
        title=title,
        year=year,
        content_type=content_type,
        tmdb_id=tmdb_id,
        original_language="en",
    )
    db.add(rel)
    db.flush()
    return rel


def _link_disc_to_release(db, release, fingerprint=None):
    """Helper: create a disc and link it to a release."""
    fp = fingerprint or f"dvd-{uuid.uuid4().hex[:8]}"
    disc = Disc(fingerprint=fp, format="DVD", status="unverified")
    db.add(disc)
    db.flush()
    db.execute(
        DiscRelease.__table__.insert().values(disc_id=disc.id, release_id=release.id)
    )
    db.flush()
    return disc


class TestSearch:
    """GET /v1/search"""

    def test_search_by_title(self, client, db_session):
        """Search finds a release by title substring."""
        _seed_release(db_session)
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Matrix"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 1
        assert data["results"][0]["title"] == "The Matrix"
        assert "request_id" in data

    def test_search_case_insensitive(self, client, db_session):
        """Search is case-insensitive."""
        _seed_release(db_session)
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "the matrix"})
        assert resp.status_code == 200
        assert resp.json()["total_results"] == 1

    def test_search_no_results(self, client, db_session):
        """Search for non-existent title returns empty results, not error."""
        resp = client.get("/v1/search", params={"q": "Nonexistent Film XYZ"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 0
        assert data["results"] == []
        assert data["total_pages"] == 0

    def test_search_filter_by_year(self, client, db_session):
        """Year filter narrows results."""
        _seed_release(db_session, title="Film A", year=1999)
        _seed_release(db_session, title="Film B", year=2003)
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Film", "year": 2003})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 1
        assert data["results"][0]["title"] == "Film B"

    def test_search_filter_by_type(self, client, db_session):
        """Type filter narrows results."""
        _seed_release(db_session, title="Film A", content_type="movie")
        _seed_release(db_session, title="Film B", content_type="tv")
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Film", "type": "tv"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 1
        assert data["results"][0]["title"] == "Film B"

    def test_search_pagination(self, client, db_session):
        """With >20 results, pagination fields reflect multiple pages."""
        for i in range(25):
            _seed_release(db_session, title=f"Film {i:03d}", year=2000 + (i % 5))
        db_session.commit()

        # Page 1
        resp = client.get("/v1/search", params={"q": "Film", "page": 1})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 25
        assert data["total_pages"] == 2
        assert data["page"] == 1
        assert len(data["results"]) == 20

        # Page 2
        resp = client.get("/v1/search", params={"q": "Film", "page": 2})
        data = resp.json()
        assert data["page"] == 2
        assert len(data["results"]) == 5

    def test_search_page_beyond_results(self, client, db_session):
        """Page beyond available results returns empty list."""
        _seed_release(db_session)
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Matrix", "page": 999})
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"] == []
        assert data["total_results"] == 1  # total still reported

    def test_search_missing_query(self, client):
        """Missing q parameter returns 400."""
        resp = client.get("/v1/search")
        assert resp.status_code == 400
        data = resp.json()
        assert data["error"] == "bad_request"
        assert "request_id" in data

    def test_search_empty_query(self, client):
        """Empty q parameter returns 400."""
        resp = client.get("/v1/search", params={"q": ""})
        assert resp.status_code == 400

    def test_search_has_request_id(self, client, db_session):
        """Response includes request_id."""
        _seed_release(db_session)
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Matrix"})
        assert resp.status_code == 200
        assert "request_id" in resp.json()

    def test_search_disc_count(self, client, db_session):
        """disc_count reflects actual linked discs."""
        rel = _seed_release(db_session)
        _link_disc_to_release(db_session, rel, "dvd-001")
        _link_disc_to_release(db_session, rel, "dvd-002")
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "Matrix"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"][0]["disc_count"] == 2

    def test_search_non_adjacent_tokens_and_punctuation(self, client, db_session):
        """Partial multi-token and punctuation-insensitive queries match."""
        r1 = _seed_release(
            db_session,
            title="Mickey Mouse Clubhouse: I Heart Minnie",
            year=2012,
            content_type="tv_series",
        )
        r2 = _seed_release(db_session, title="WALL·E", year=2008, content_type="movie")
        r3 = _seed_release(
            db_session,
            title="Star Trek: The Next Generation",
            year=1987,
            content_type="tv_series",
        )
        _link_disc_to_release(db_session, r1, "dvd-minnie")
        _link_disc_to_release(db_session, r2, "dvd-walle")
        _link_disc_to_release(db_session, r3, "dvd-tng")
        db_session.commit()

        assert client.get("/v1/search", params={"q": "Mickey Minnie"}).json()["results"][0]["title"] == r1.title
        assert client.get("/v1/search", params={"q": "Wall E"}).json()["results"][0]["title"] == "WALL·E"
        assert (
            client.get("/v1/search", params={"q": "Star Trek The Next Generation"}).json()["results"][0]["title"]
            == r3.title
        )

    def test_search_matches_edition_and_disc_label(self, client, db_session):
        """Query terms spanning release title and disc edition_name/disc_label match."""
        rel = _seed_release(db_session, title="Mickey Mouse Clubhouse", year=2006, content_type="tv_series")
        disc = Disc(
            fingerprint="dvd-club-1",
            format="DVD",
            status="verified",
            edition_name="I Heart Minnie",
            disc_label="Minnie Disc",
        )
        db_session.add(disc)
        db_session.flush()
        db_session.add(DiscRelease(disc_id=disc.id, release_id=rel.id))
        db_session.commit()

        resp = client.get("/v1/search", params={"q": "I Heart Minnie"})
        assert resp.status_code == 200
        assert resp.json()["results"][0]["title"] == "Mickey Mouse Clubhouse"

    def test_search_fuzzy_typo_and_relevance_order(self, client, db_session):
        """Typo queries match and exact title matches rank first."""
        r_exact = _seed_release(db_session, title="Minnie", year=2020)
        r_sub = _seed_release(db_session, title="Mickey Mouse Clubhouse: I Heart Minnie", year=2012)
        r_bmg = _seed_release(db_session, title="Blue Man Group", year=2000)
        _link_disc_to_release(db_session, r_exact, "dvd-m1")
        _link_disc_to_release(db_session, r_sub, "dvd-m2")
        _link_disc_to_release(db_session, r_bmg, "dvd-bmg")
        db_session.commit()

        minnie_titles = [r["title"] for r in client.get("/v1/search", params={"q": "Minnie"}).json()["results"]]
        assert minnie_titles[0] == "Minnie"

        typo_minnie = client.get("/v1/search", params={"q": "Minie"}).json()["results"]
        assert any(r["title"] == "Minnie" for r in typo_minnie)

        typo_bmg = client.get("/v1/search", params={"q": "Blueman Group"}).json()["results"]
        assert any(r["title"] == "Blue Man Group" for r in typo_bmg)

    def test_search_punctuation_only_and_wildcard_escaping(self, client, db_session):
        """Punctuation-only queries return empty; % wildcard does not match everything."""
        rel = _seed_release(db_session, title="The Matrix", year=1999)
        _link_disc_to_release(db_session, rel, "dvd-matrix")
        db_session.commit()

        punct_resp = client.get("/v1/search", params={"q": "!!!"})
        assert punct_resp.status_code == 200
        assert punct_resp.json()["results"] == []

        wild_resp = client.get("/v1/search", params={"q": "%"})
        assert wild_resp.status_code == 200
        assert wild_resp.json()["results"] == []

    def test_search_broad_query_sql_fast_path(self, client, db_session):
        """Broad queries (>200 title matches) paginate in SQL with exact match first."""
        exact = _seed_release(db_session, title="Seed", year=2020)
        _link_disc_to_release(db_session, exact, "dvd-seed-exact")
        for i in range(220):
            rel = _seed_release(db_session, title=f"Seed Movie {i:03d}", year=2024)
            _link_disc_to_release(db_session, rel, f"dvd-seed-{i:03d}")
        db_session.commit()

        resp1 = client.get("/v1/search", params={"q": "Seed", "page": 1})
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["total_results"] == 221
        assert data1["total_pages"] == 12
        assert len(data1["results"]) == 20
        assert data1["results"][0]["title"] == "Seed"

        resp2 = client.get("/v1/search", params={"q": "Seed", "page": 2})
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["total_results"] == 221
        assert len(data2["results"]) == 20
