"""Tests for direct TMDB v3 API integration."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from ovid.tmdb import TMDBAuthError, get_movie, get_tv, has_tmdb_credentials, search_movies


def _mock_response(status_code: int = 200, payload: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload or {}
    resp.raise_for_status.return_value = None
    return resp


def test_has_tmdb_credentials(monkeypatch) -> None:
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    assert has_tmdb_credentials() is False

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "eyJ_tok")
    assert has_tmdb_credentials() is True

    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("TMDB_API_KEY", "v3key")
    assert has_tmdb_credentials() is True


def test_search_movies_returns_empty_without_credentials(monkeypatch) -> None:
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)

    with patch("ovid.tmdb.requests.get") as mock_get:
        assert search_movies("Bolt") == []
        assert get_movie(13053) is None
        mock_get.assert_not_called()


def test_search_movies_uses_bearer_token_for_access_token(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_access_token")
    monkeypatch.delenv("TMDB_API_KEY", raising=False)

    mock_resp = _mock_response(
        200,
        {
            "results": [
                {
                    "id": 13053,
                    "title": "Bolt",
                    "release_date": "2008-11-21",
                    "overview": "A canine star.",
                }
            ]
        },
    )
    with patch("ovid.tmdb.requests.get", return_value=mock_resp) as mock_get:
        results = search_movies("Bolt")

    assert results == [
        {
            "id": 13053,
            "title": "Bolt",
            "year": "2008",
            "overview": "A canine star.",
            "media_type": "movie",
        }
    ]
    call = mock_get.call_args
    assert call.args[0] == "https://api.themoviedb.org/3/search/multi"
    assert call.kwargs["headers"]["Authorization"] == "Bearer jwt_access_token"
    assert call.kwargs["headers"]["Accept"] == "application/json"
    assert call.kwargs["params"] == {"query": "Bolt"}
    assert call.kwargs["timeout"] == 10


def test_search_movies_autodetects_jwt_in_tmdb_api_key(monkeypatch) -> None:
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("TMDB_API_KEY", "eyJhbGciOiJIUzI1NiJ9.payload.sig")

    mock_resp = _mock_response(200, {"results": []})
    with patch("ovid.tmdb.requests.get", return_value=mock_resp) as mock_get:
        search_movies("Bolt")

    call = mock_get.call_args
    assert call.kwargs["headers"]["Authorization"] == "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
    assert call.kwargs["params"] == {"query": "Bolt"}


def test_search_movies_uses_api_key_param_for_v3_key(monkeypatch) -> None:
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("TMDB_API_KEY", "abc123v3key")

    mock_resp = _mock_response(200, {"results": []})
    with patch("ovid.tmdb.requests.get", return_value=mock_resp) as mock_get:
        search_movies("Bolt")

    call = mock_get.call_args
    assert "Authorization" not in call.kwargs["headers"]
    assert call.kwargs["params"] == {"query": "Bolt", "api_key": "abc123v3key"}


def test_tmdb_401_raises_auth_error(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "bad_token")
    mock_resp = _mock_response(401, {"status_message": "Invalid API key"})

    with patch("ovid.tmdb.requests.get", return_value=mock_resp):
        with pytest.raises(TMDBAuthError):
            search_movies("Bolt")


def test_get_movie_fetches_without_append_to_response(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    mock_resp = _mock_response(
        200,
        {
            "id": 13053,
            "title": "Bolt",
            "release_date": "2008-11-21",
            "imdb_id": "tt0397892",
            "overview": "A canine star.",
        },
    )
    with patch("ovid.tmdb.requests.get", return_value=mock_resp) as mock_get:
        details = get_movie(13053)

    assert details == {
        "id": 13053,
        "title": "Bolt",
        "year": "2008",
        "imdb_id": "tt0397892",
        "overview": "A canine star.",
    }
    call = mock_get.call_args
    assert call.args[0] == "https://api.themoviedb.org/3/movie/13053"
    assert call.kwargs["params"] == {}
    assert call.kwargs["timeout"] == 10


def test_search_movies_partial_fallback_finds_prefix_title(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")

    responses = [
        _mock_response(200, {"results": []}),
        _mock_response(
            200,
            {
                "results": [
                    {
                        "id": 999,
                        "media_type": "movie",
                        "title": "Other Film",
                        "release_date": "2020-01-01",
                        "overview": "",
                    },
                    {
                        "id": 4242,
                        "media_type": "tv",
                        "name": "Mickey Mouse Clubhouse: I Heart Minnie",
                        "first_air_date": "2012-02-07",
                        "overview": "Minnie compilation.",
                    },
                    {"id": 777, "media_type": "person", "name": "Minnie Driver"},
                ]
            },
        ),
    ]
    with patch("ovid.tmdb.requests.get", side_effect=responses) as mock_get:
        results = search_movies("I Heart Minnie")

    assert mock_get.call_count == 2
    assert mock_get.call_args_list[1].kwargs["params"]["query"] == "Minnie"
    assert results[0]["title"] == "Mickey Mouse Clubhouse: I Heart Minnie"
    assert results[0]["media_type"] == "tv"
    assert all(r["id"] != 777 for r in results)


def test_search_movies_direct_tv_ref_and_url(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")

    tv_resp = _mock_response(
        200,
        {"id": 2309, "name": "Mickey Mouse Clubhouse", "first_air_date": "2006-05-05", "overview": "Clubhouse"},
    )
    ext_resp = _mock_response(200, {"imdb_id": "tt0784896"})
    with patch("ovid.tmdb.requests.get", side_effect=[tv_resp, ext_resp]):
        results = search_movies("tv:2309")
    assert results == [
        {
            "id": 2309,
            "title": "Mickey Mouse Clubhouse",
            "year": "2006",
            "imdb_id": "tt0784896",
            "overview": "Clubhouse",
            "media_type": "tv",
        }
    ]

    movie_resp = _mock_response(
        200,
        {"id": 78, "title": "Blade Runner", "release_date": "1982-06-25", "imdb_id": "tt0083658", "overview": "Replicants"},
    )
    with patch("ovid.tmdb.requests.get", return_value=movie_resp):
        url_results = search_movies("https://www.themoviedb.org/movie/78-blade-runner")
    assert len(url_results) == 1
    assert url_results[0]["title"] == "Blade Runner"


def test_get_movie_and_get_tv_return_none_on_404(monkeypatch) -> None:
    import requests

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    err_resp = MagicMock(status_code=404)
    http_err = requests.HTTPError("404 Not Found", response=err_resp)
    mock_resp = MagicMock()
    mock_resp.status_code = 404
    mock_resp.raise_for_status.side_effect = http_err

    with patch("ovid.tmdb.requests.get", return_value=mock_resp):
        assert get_movie(99999999) is None
        assert get_tv(99999999) is None
