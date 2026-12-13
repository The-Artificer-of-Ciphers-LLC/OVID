"""Unit tests for Phase 2 community voting (OVIDClient + ``ovid vote`` CLI)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import click
import pytest
from click.testing import CliRunner

from ovid.cli import main
from ovid.client import OVIDClient

PATCH_CLIENT = "ovid.client.OVIDClient"

SAMPLE_VOTE_SUMMARY = {
    "request_id": "req-vote-1",
    "fingerprint": "sha256:deadbeef",
    "status": "pending_identification",
    "quorum_required": 3,
    "weight_threshold": 2.0,
    "approve_count": 2,
    "reject_count": 0,
    "abstain_count": 1,
    "approve_weight": 1.5,
    "reject_weight": 0.0,
    "total_voters": 3,
    "auto_resolved": False,
    "resolved_action": None,
    "votes": [
        {
            "user_id": "u1",
            "username": "alice",
            "vote": "approve",
            "weight": 1.0,
            "rationale": "Matches theatrical release",
        },
        {
            "user_id": "u2",
            "username": "bob",
            "vote": "approve",
            "weight": 0.5,
            "rationale": None,
        },
        {
            "user_id": "u3",
            "username": "carol",
            "vote": "abstain",
            "weight": 1.0,
            "rationale": "Not sure",
        },
    ],
}

SAMPLE_AUTO_RESOLVED_SUMMARY = {
    **SAMPLE_VOTE_SUMMARY,
    "status": "verified",
    "approve_count": 3,
    "approve_weight": 2.5,
    "auto_resolved": True,
    "resolved_action": "approved",
}


def _mock_response(status_code: int, json_data: dict | None = None, text: str = "") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


# ---------------------------------------------------------------------------
# OVIDClient.vote_disc
# ---------------------------------------------------------------------------


class TestVoteDisc:
    @pytest.mark.parametrize("vote_choice", ["approve", "reject", "abstain"])
    @patch("ovid.client.requests.Session.post")
    def test_vote_choices_without_rationale(
        self, mock_post: MagicMock, vote_choice: str
    ) -> None:
        mock_post.return_value = _mock_response(200, SAMPLE_VOTE_SUMMARY)
        client = OVIDClient(base_url="http://test:8000", token="tok-123")

        result = client.vote_disc("sha256:deadbeef", vote_choice)

        assert result["fingerprint"] == "sha256:deadbeef"
        mock_post.assert_called_once_with(
            "http://test:8000/v1/disc/sha256:deadbeef/vote",
            json={"vote": vote_choice},
            headers={"Authorization": "Bearer tok-123"},
        )

    @patch("ovid.client.requests.Session.post")
    def test_vote_with_rationale_and_201(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _mock_response(201, SAMPLE_AUTO_RESOLVED_SUMMARY)
        client = OVIDClient(base_url="http://test:8000", token="tok-123")

        result = client.vote_disc(
            "sha256:deadbeef",
            "approve",
            rationale="Verified runtime and chapters",
        )

        assert result["auto_resolved"] is True
        assert result["resolved_action"] == "approved"
        mock_post.assert_called_once_with(
            "http://test:8000/v1/disc/sha256:deadbeef/vote",
            json={"vote": "approve", "rationale": "Verified runtime and chapters"},
            headers={"Authorization": "Bearer tok-123"},
        )

    @patch("ovid.client.requests.Session.post")
    def test_vote_without_token_omits_auth_header(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _mock_response(
            401, json_data={"error": "unauthorized", "message": "Authentication required"}
        )
        client = OVIDClient(base_url="http://test:8000")

        with pytest.raises(click.ClickException, match="401"):
            client.vote_disc("sha256:deadbeef", "approve")

        call_kwargs = mock_post.call_args.kwargs
        assert "Authorization" not in call_kwargs["headers"]

    @pytest.mark.parametrize("status_code", [400, 403, 404, 422, 500])
    @patch("ovid.client.requests.Session.post")
    def test_vote_http_errors_raise(self, mock_post: MagicMock, status_code: int) -> None:
        mock_post.return_value = _mock_response(
            status_code,
            json_data={"message": f"Error {status_code}"},
        )
        client = OVIDClient(base_url="http://test:8000", token="tok-123")

        with pytest.raises(click.ClickException, match=str(status_code)):
            client.vote_disc("sha256:deadbeef", "reject")


# ---------------------------------------------------------------------------
# OVIDClient.get_disc_votes
# ---------------------------------------------------------------------------


class TestGetDiscVotes:
    @patch("ovid.client.requests.Session.get")
    def test_get_votes_success(self, mock_get: MagicMock) -> None:
        mock_get.return_value = _mock_response(200, SAMPLE_VOTE_SUMMARY)
        client = OVIDClient(base_url="http://test:8000")

        result = client.get_disc_votes("sha256:deadbeef")

        assert result["approve_count"] == 2
        assert result["total_voters"] == 3
        mock_get.assert_called_once_with("http://test:8000/v1/disc/sha256:deadbeef/votes")

    @pytest.mark.parametrize("status_code", [404, 500])
    @patch("ovid.client.requests.Session.get")
    def test_get_votes_error_raises(self, mock_get: MagicMock, status_code: int) -> None:
        mock_get.return_value = _mock_response(
            status_code,
            json_data={"message": "Not found" if status_code == 404 else "Server error"},
        )
        client = OVIDClient(base_url="http://test:8000")

        with pytest.raises(click.ClickException, match=str(status_code)):
            client.get_disc_votes("sha256:missing")


# ---------------------------------------------------------------------------
# `ovid vote` CLI
# ---------------------------------------------------------------------------


class TestVoteCLI:
    @pytest.mark.parametrize("vote_choice", ["approve", "reject", "abstain", "APPROVE"])
    @patch(PATCH_CLIENT)
    def test_vote_choices_human_output(
        self, MockClient: MagicMock, vote_choice: str
    ) -> None:
        instance = MockClient.return_value
        instance.token = "tok-abc"
        instance.vote_disc.return_value = SAMPLE_VOTE_SUMMARY

        runner = CliRunner()
        result = runner.invoke(main, ["vote", "sha256:deadbeef", vote_choice])

        assert result.exit_code == 0
        instance.vote_disc.assert_called_once_with(
            "sha256:deadbeef", vote_choice.lower(), rationale=None
        )
        assert "approve=2" in result.output
        assert "reject=0" in result.output
        assert "abstain=1" in result.output
        assert "3/3" in result.output
        assert "not yet auto-resolved" in result.output.lower()

    @patch(PATCH_CLIENT)
    def test_vote_with_rationale_and_auto_resolved(self, MockClient: MagicMock) -> None:
        instance = MockClient.return_value
        instance.token = "tok-abc"
        instance.vote_disc.return_value = SAMPLE_AUTO_RESOLVED_SUMMARY

        runner = CliRunner()
        result = runner.invoke(
            main,
            [
                "vote",
                "sha256:deadbeef",
                "approve",
                "--rationale",
                "Confirmed via disc scan",
                "--api-url",
                "https://custom.api",
                "--token",
                "tok-abc",
            ],
        )

        assert result.exit_code == 0
        MockClient.assert_called_once_with(base_url="https://custom.api", token="tok-abc")
        instance.vote_disc.assert_called_once_with(
            "sha256:deadbeef", "approve", rationale="Confirmed via disc scan"
        )
        assert "auto-resolved" in result.output.lower()
        assert "approved" in result.output.lower()

    @patch(PATCH_CLIENT)
    def test_vote_json_output(self, MockClient: MagicMock) -> None:
        instance = MockClient.return_value
        instance.token = "tok-abc"
        instance.vote_disc.return_value = SAMPLE_AUTO_RESOLVED_SUMMARY

        runner = CliRunner()
        result = runner.invoke(main, ["vote", "sha256:deadbeef", "approve", "--json"])

        assert result.exit_code == 0
        parsed = json.loads(result.output)
        assert parsed["fingerprint"] == "sha256:deadbeef"
        assert parsed["auto_resolved"] is True
        assert parsed["resolved_action"] == "approved"

    @patch(PATCH_CLIENT)
    def test_vote_requires_login(self, MockClient: MagicMock) -> None:
        instance = MockClient.return_value
        instance.token = None

        runner = CliRunner()
        result = runner.invoke(main, ["vote", "sha256:deadbeef", "approve"])

        assert result.exit_code == 1
        assert "Not logged in" in result.output
        instance.vote_disc.assert_not_called()

    @patch(PATCH_CLIENT)
    def test_vote_http_error_exits_nonzero(self, MockClient: MagicMock) -> None:
        instance = MockClient.return_value
        instance.token = "tok-abc"
        instance.vote_disc.side_effect = click.ClickException(
            "API vote_disc failed (403): Forbidden"
        )

        runner = CliRunner()
        result = runner.invoke(main, ["vote", "sha256:deadbeef", "reject"])

        assert result.exit_code == 1
        assert "403" in result.output

    def test_vote_invalid_choice_rejected(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["vote", "sha256:deadbeef", "maybe"])

        assert result.exit_code == 2
        assert "Invalid value" in result.output
