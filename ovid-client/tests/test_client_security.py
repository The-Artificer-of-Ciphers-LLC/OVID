"""Security regression tests for ovid-client."""

from __future__ import annotations

import os
import stat
import threading
import time
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import click
import pytest

from ovid.bdmt_parser import parse_bdmt
from ovid.client import OVIDClient
from ovid.config import save_config
from ovid.ifo_parser import _parse_pgci
from ovid.login import run_login
from ovid.readers.bd_folder import BDFolderReader
from ovid.readers.folder import FolderReader
from ovid.readers.iso import _MAX_IFO_BYTES, _BoundedBytesIO


# ---------------------------------------------------------------------------
# ovid/login.py — OAuth state CSRF & HTTPS enforcement
# ---------------------------------------------------------------------------


class TestLoginSecurity:
    @pytest.mark.parametrize(
        "query",
        [
            "code=stolen_code",  # missing state
            "code=stolen_code&state=wrong_state",  # mismatched state
        ],
    )
    def test_rejects_missing_or_mismatched_state_in_callback(
        self, query: str
    ) -> None:
        import io

        captured: dict[str, object] = {}

        class FakeServer:
            def __init__(self, addr, handler_cls):
                self.server_address = ("127.0.0.1", 54321)
                captured["handler_cls"] = handler_cls

            def serve_forever(self) -> None:
                handler_cls = captured["handler_cls"]
                handler = handler_cls.__new__(handler_cls)
                handler.path = f"/callback?{query}"
                handler.wfile = io.BytesIO()
                handler.responses = []
                handler.send_response = lambda code: handler.responses.append(code)
                handler.send_header = lambda k, v: None
                handler.end_headers = lambda: None
                handler.do_GET()
                captured["responses"] = handler.responses

            def shutdown(self) -> None:
                pass

            def server_close(self) -> None:
                pass

        with patch("ovid.login.HTTPServer", FakeServer):
            with pytest.raises(RuntimeError, match="state_mismatch"):
                run_login(
                    api_url="https://api.oviddb.org",
                    open_browser=False,
                    timeout_secs=1.0,
                    echo_fn=lambda _: None,
                )
        assert captured["responses"] == [400]

    def test_rejects_non_loopback_http_api_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OVID_ALLOW_INSECURE_HTTP", raising=False)
        with pytest.raises(ValueError, match="Refusing insecure login"):
            run_login(api_url="http://api.example.com", open_browser=False)


# ---------------------------------------------------------------------------
# ovid/client.py — URL encoding & HTTPS Bearer token enforcement
# ---------------------------------------------------------------------------


class TestClientSecurity:
    @patch("ovid.client.requests.Session.get")
    def test_url_encodes_fingerprint_path_segments(self, mock_get: MagicMock) -> None:
        mock_get.return_value = MagicMock(status_code=404)
        client = OVIDClient(base_url="https://api.oviddb.org")
        client.lookup("../../admin?x=1#frag")
        mock_get.assert_called_once_with(
            "https://api.oviddb.org/v1/disc/..%2F..%2Fadmin%3Fx%3D1%23frag"
        )

    @patch("ovid.client.requests.Session.patch")
    def test_url_encodes_set_id(self, mock_patch: MagicMock) -> None:
        mock_patch.return_value = MagicMock(status_code=200, json=lambda: {"id": "1"})
        client = OVIDClient(base_url="https://api.oviddb.org", token="tok")
        client.patch_set("../other", edition_name="Special")
        called_url = mock_patch.call_args.args[0]
        assert called_url == "https://api.oviddb.org/v1/set/..%2Fother"

    def test_rejects_bearer_token_over_external_http(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OVID_ALLOW_INSECURE_HTTP", raising=False)
        client = OVIDClient(base_url="http://api.example.com", token="secret-jwt")

        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.me()
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.submit({"fingerprint": "sha256:abc"})
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.register({"fingerprint": "sha256:abc"})
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.create_set(release_id="rel-1")
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.patch_set("set-1", edition_name="x")
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.patch_disc_titles("sha256:abc", [])
        with pytest.raises(click.ClickException, match="Refusing to send Bearer token"):
            client.vote_disc("sha256:abc", "approve")

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "http://[::1]:8000",
            "http://testserver:8000",
        ],
    )
    @patch("ovid.client.requests.Session.get")
    def test_allows_loopback_and_testserver_http_with_token(
        self, mock_get: MagicMock, url: str
    ) -> None:
        mock_get.return_value = MagicMock(status_code=200, json=lambda: {"username": "u"})
        client = OVIDClient(base_url=url, token="secret-jwt")
        assert client.me()["username"] == "u"

    @patch("ovid.client.requests.Session.get")
    def test_allows_external_http_when_override_set(
        self, mock_get: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OVID_ALLOW_INSECURE_HTTP", "1")
        mock_get.return_value = MagicMock(status_code=200, json=lambda: {"username": "u"})
        client = OVIDClient(base_url="http://api.example.com", token="secret-jwt")
        assert client.me()["username"] == "u"


# ---------------------------------------------------------------------------
# ovid/config.py — 0o700 parent directory permissions
# ---------------------------------------------------------------------------


class TestConfigSecurity:
    def test_config_parent_dir_created_with_0700(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "ovid_cfg" / "config.toml"
        save_config({"default_server": "https://api.oviddb.org"}, path=cfg_file)
        dir_mode = stat.S_IMODE(cfg_file.parent.stat().st_mode)
        file_mode = stat.S_IMODE(cfg_file.stat().st_mode)
        assert dir_mode == 0o700
        assert file_mode == 0o600


# ---------------------------------------------------------------------------
# ovid/ifo_parser.py — zero/negative cell_index bounds check
# ---------------------------------------------------------------------------


class TestIfoParserSecurity:
    def test_zero_cell_index_does_not_read_negative_offset(self) -> None:
        # Build a minimal VTS_PGCI table with 1 PGC whose program map has cell_index=0
        data = bytearray(0x200)
        # VTS_PGCI sector pointer at 0x00CC (1-based sector 1 -> byte offset 0x100? No, 2048 bytes/sector)
        # Actually use a 4096-byte buffer so sector 1 is at 2048 (0x800)
        data = bytearray(4096)
        import struct

        struct.pack_into(">I", data, 0x00CC, 1)  # VTS_PGCI at sector 1 (0x800)
        pgci_start = 2048
        struct.pack_into(">H", data, pgci_start, 1)  # nr_pgcs = 1
        # PGC #1 entry at pgci_start + 8: 4 bytes category + 4 bytes relative offset
        pgc_rel = 16
        struct.pack_into(">I", data, pgci_start + 8 + 4, pgc_rel)
        pgc_abs = pgci_start + pgc_rel
        # nr_of_programs = 1 at pgc_abs + 2, nr_of_cells = 1 at pgc_abs + 3
        data[pgc_abs + 2] = 1
        data[pgc_abs + 3] = 1
        # playback time at pgc_abs + 4..7 (BCD 00:01:00.00 -> 60s)
        data[pgc_abs + 4 : pgc_abs + 8] = b"\x00\x01\x00\x00"
        # pgm_map_rel at 0xE6, cell_pb_rel at 0xE8
        struct.pack_into(">H", data, pgc_abs + 0xE6, 0xEC)
        struct.pack_into(">H", data, pgc_abs + 0xE8, 0xF0)
        # Program map entry: cell_index = 0 (invalid! 1-based expected)
        data[pgc_abs + 0xEC] = 0
        # Put non-zero BCD bytes just before cell_pb_abs to ensure they are NOT read
        data[pgc_abs + 0xF0 - 24 : pgc_abs + 0xF0 - 20] = b"\x01\x00\x00\x00"

        pgcs = _parse_pgci(bytes(data), pgci_start)
        assert len(pgcs) == 1
        assert pgcs[0].chapter_start_times == []


# ---------------------------------------------------------------------------
# ovid/bdmt_parser.py & readers — size caps & XML DOCTYPE/ENTITY rejection
# ---------------------------------------------------------------------------


class TestBdmtAndReaderSecurity:
    @pytest.mark.parametrize(
        "xml_payload",
        [
            b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><disclib/>',
            b'<?xml version="1.0"?><!doctype foo><disclib/>',
            b'<?xml version="1.0"?><!ENTITY test "abc"><disclib/>',
        ],
    )
    def test_bdmt_rejects_doctype_and_entity(self, tmp_path: Path, xml_payload: bytes) -> None:
        p = tmp_path / "bdmt_eng.xml"
        p.write_bytes(xml_payload)
        assert parse_bdmt(p) is None

    def test_bdmt_rejects_oversized_file(self, tmp_path: Path) -> None:
        p = tmp_path / "bdmt_eng.xml"
        p.write_bytes(b" " * (1 * 1024 * 1024 + 10))
        assert parse_bdmt(p) is None

    def test_folder_reader_rejects_oversized_ifo(self, tmp_path: Path) -> None:
        vts = tmp_path / "VIDEO_TS"
        vts.mkdir()
        ifo = vts / "VIDEO_TS.IFO"
        with open(ifo, "wb") as fh:
            fh.seek(16 * 1024 * 1024 + 1)
            fh.write(b"\x00")

        reader = FolderReader(str(tmp_path))
        with pytest.raises(ValueError, match="exceeds"):
            reader.read_ifo("VIDEO_TS.IFO")

    def test_bd_folder_reader_rejects_oversized_mpls_and_aacs(self, tmp_path: Path) -> None:
        bdmv = tmp_path / "BDMV"
        playlist = bdmv / "PLAYLIST"
        playlist.mkdir(parents=True)
        aacs = tmp_path / "AACS"
        aacs.mkdir()

        mpls = playlist / "00000.mpls"
        with open(mpls, "wb") as fh:
            fh.seek(16 * 1024 * 1024 + 1)
            fh.write(b"\x00")

        unit_key = aacs / "Unit_Key_RO.inf"
        with open(unit_key, "wb") as fh:
            fh.seek(16 * 1024 * 1024 + 1)
            fh.write(b"\x00")

        reader = BDFolderReader(str(tmp_path))
        with pytest.raises(ValueError, match="exceeds"):
            reader.read_mpls("00000.mpls")
        with pytest.raises(ValueError, match="exceeds"):
            reader.read_aacs_file("Unit_Key_RO.inf")

    def test_iso_bounded_buffer_rejects_oversized_ifo(self) -> None:
        buf = _BoundedBytesIO(_MAX_IFO_BYTES)
        buf.write(b"a" * _MAX_IFO_BYTES)
        with pytest.raises(ValueError, match="exceeds"):
            buf.write(b"b")
