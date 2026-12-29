"""Tests for hybrid ML-DSA-87 + Ed25519 signing and verification (ADR-0002)."""

import base64
import hashlib
import json
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app import pqc_signing
from app.pqc_signing import (
    ALGORITHM,
    PqcUnavailableError,
    SignatureVerificationError,
    find_openssl_bin,
    generate_hybrid_keypair,
    sign_file,
    supports_mldsa87,
    verify_file_signature,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_CLI_PATH = _REPO_ROOT / "scripts" / "pqc_sign.py"


def _sample_envelope(payload: bytes, key_id: str = "ovid-release-2026", version: int = 2) -> dict:
    return {
        "version": version,
        "algorithm": ALGORITHM,
        "key_id": key_id,
        "signed_at": "2026-12-12T00:00:00Z",
        "filename": "artifact.bin",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "mldsa87_sig": base64.b64encode(b"fake-mldsa-sig").decode("ascii"),
        "ed25519_sig": base64.b64encode(b"fake-ed25519-sig").decode("ascii"),
    }


def _sample_bundle(key_id: str = "ovid-release-2026", version: int = 2) -> dict:
    return {
        "version": version,
        "key_id": key_id,
        "algorithm": ALGORITHM,
        "mldsa87_public_key_pem": "-----BEGIN PUBLIC KEY-----\nTEST\n-----END PUBLIC KEY-----\n",
        "ed25519_public_key_pem": "-----BEGIN PUBLIC KEY-----\nTEST\n-----END PUBLIC KEY-----\n",
    }


# ---------------------------------------------------------------------------
# Unconditional tests (run on Ubuntu 24.04 CI without OpenSSL 3.5+)
# ---------------------------------------------------------------------------

class TestEnvelopeValidationAndFailClosed:
    def test_rejects_bad_version(self, tmp_path):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        for bad_ver in (0, 3, True, "2"):
            env = _sample_envelope(payload, version=bad_ver)
            with pytest.raises(SignatureVerificationError, match="version"):
                verify_file_signature(artifact, env, _sample_bundle())

    def test_rejects_missing_or_empty_key_id_in_bundle_or_envelope(self, tmp_path):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        env_no_kid = _sample_envelope(payload)
        env_no_kid["key_id"] = ""
        with pytest.raises(SignatureVerificationError, match="key_id"):
            verify_file_signature(artifact, env_no_kid, _sample_bundle())

        bundle_no_kid = _sample_bundle()
        del bundle_no_kid["key_id"]
        with pytest.raises(SignatureVerificationError, match="key_id"):
            verify_file_signature(artifact, _sample_envelope(payload), bundle_no_kid)

        bundle_empty_kid = _sample_bundle(key_id="   ")
        with pytest.raises(SignatureVerificationError, match="key_id"):
            verify_file_signature(artifact, _sample_envelope(payload), bundle_empty_kid)

    def test_v2_rejects_filename_mismatch_unless_allowed(self, tmp_path, monkeypatch):
        artifact = tmp_path / "downloaded-temp.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        env = _sample_envelope(payload)  # filename="artifact.bin"
        with pytest.raises(SignatureVerificationError, match="filename mismatch"):
            verify_file_signature(artifact, env, _sample_bundle())

        monkeypatch.setattr(pqc_signing, "find_openssl_bin", lambda require_mldsa87=True: "/fake/openssl")
        monkeypatch.setattr(pqc_signing, "supports_mldsa87", lambda openssl_bin=None: True)

        def _ok_run(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            res.stdout = ""
            res.stderr = ""
            return res

        monkeypatch.setattr(pqc_signing.subprocess, "run", _ok_run)
        verified = verify_file_signature(
            artifact, env, _sample_bundle(), allow_filename_mismatch=True
        )
        assert verified["filename"] == "artifact.bin"

    def test_multikey_bundle_rotation_revoked_and_expired(self, tmp_path, monkeypatch):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        monkeypatch.setattr(pqc_signing, "find_openssl_bin", lambda require_mldsa87=True: "/fake/openssl")
        monkeypatch.setattr(pqc_signing, "supports_mldsa87", lambda openssl_bin=None: True)

        def _ok_run(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            res.stdout = ""
            res.stderr = ""
            return res

        monkeypatch.setattr(pqc_signing.subprocess, "run", _ok_run)

        multi_bundle = {
            "version": 2,
            "algorithm": ALGORITHM,
            "keys": {
                "active-key": {
                    "mldsa87_public_key_pem": "-----BEGIN PUBLIC KEY-----\nA\n-----END PUBLIC KEY-----\n",
                    "ed25519_public_key_pem": "-----BEGIN PUBLIC KEY-----\nA\n-----END PUBLIC KEY-----\n",
                    "not_after": "2099-01-01T00:00:00Z",
                },
                "revoked-key": {
                    "mldsa87_public_key_pem": "-----BEGIN PUBLIC KEY-----\nR\n-----END PUBLIC KEY-----\n",
                    "ed25519_public_key_pem": "-----BEGIN PUBLIC KEY-----\nR\n-----END PUBLIC KEY-----\n",
                    "revoked": True,
                },
                "expired-key": {
                    "mldsa87_public_key_pem": "-----BEGIN PUBLIC KEY-----\nE\n-----END PUBLIC KEY-----\n",
                    "ed25519_public_key_pem": "-----BEGIN PUBLIC KEY-----\nE\n-----END PUBLIC KEY-----\n",
                    "not_after": "2020-01-01T00:00:00Z",
                },
            },
        }

        res = verify_file_signature(artifact, _sample_envelope(payload, key_id="active-key"), multi_bundle)
        assert res["key_id"] == "active-key"

        with pytest.raises(SignatureVerificationError, match="not found"):
            verify_file_signature(artifact, _sample_envelope(payload, key_id="unknown-key"), multi_bundle)

        with pytest.raises(SignatureVerificationError, match="revoked"):
            verify_file_signature(artifact, _sample_envelope(payload, key_id="revoked-key"), multi_bundle)

        with pytest.raises(SignatureVerificationError, match="expired"):
            verify_file_signature(artifact, _sample_envelope(payload, key_id="expired-key"), multi_bundle)

    def test_rejects_bad_algorithm(self, tmp_path):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        env = _sample_envelope(payload)
        env["algorithm"] = "Ed25519"
        with pytest.raises(SignatureVerificationError, match="algorithm"):
            verify_file_signature(artifact, env, _sample_bundle())

    def test_rejects_key_id_mismatch(self, tmp_path):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        env = _sample_envelope(payload, key_id="key-a")
        bundle = _sample_bundle(key_id="key-b")
        with pytest.raises(SignatureVerificationError, match="key_id"):
            verify_file_signature(artifact, env, bundle)

    def test_rejects_sha256_mismatch(self, tmp_path):
        artifact = tmp_path / "artifact.bin"
        artifact.write_bytes(b"actual-bytes")

        env = _sample_envelope(b"different-bytes")
        with pytest.raises(SignatureVerificationError, match="sha256"):
            verify_file_signature(artifact, env, _sample_bundle())

    @pytest.mark.parametrize("field", ["mldsa87_sig", "ed25519_sig"])
    def test_rejects_missing_or_invalid_sig_fields(self, tmp_path, field):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        env = _sample_envelope(payload)
        del env[field]
        with pytest.raises(SignatureVerificationError, match=field):
            verify_file_signature(artifact, env, _sample_bundle())

        env_bad_b64 = _sample_envelope(payload)
        env_bad_b64[field] = "not!valid!base64!!!"
        with pytest.raises(SignatureVerificationError, match="base64"):
            verify_file_signature(artifact, env_bad_b64, _sample_bundle())

    def test_fails_closed_when_openssl_unavailable(self, tmp_path, monkeypatch):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)
        k1 = tmp_path / "mldsa87.key.pem"
        k2 = tmp_path / "ed25519.key.pem"
        k1.write_text("k1")
        k2.write_text("k2")

        monkeypatch.setattr(pqc_signing, "find_openssl_bin", lambda require_mldsa87=True: None)

        with pytest.raises(PqcUnavailableError):
            generate_hybrid_keypair(tmp_path / "keys")

        with pytest.raises(PqcUnavailableError):
            sign_file(artifact, k1, k2)

        with pytest.raises(PqcUnavailableError):
            verify_file_signature(artifact, _sample_envelope(payload), _sample_bundle())

    def test_mocked_hybrid_verify_requires_both_algorithms(self, tmp_path, monkeypatch):
        artifact = tmp_path / "artifact.bin"
        payload = b"hello-ovid"
        artifact.write_bytes(payload)

        monkeypatch.setattr(pqc_signing, "find_openssl_bin", lambda require_mldsa87=True: "/fake/openssl")
        monkeypatch.setattr(pqc_signing, "supports_mldsa87", lambda openssl_bin=None: True)

        # Both succeed -> pass
        calls = []

        def _ok_run(cmd, **kwargs):
            calls.append(cmd)
            res = MagicMock()
            res.returncode = 0
            res.stdout = ""
            res.stderr = ""
            return res

        monkeypatch.setattr(pqc_signing.subprocess, "run", _ok_run)
        result = verify_file_signature(artifact, _sample_envelope(payload), _sample_bundle())
        assert result["algorithm"] == ALGORITHM
        assert len(calls) == 2

        # First (ML-DSA-87) succeeds, second (Ed25519) fails -> fail closed
        idx = {"n": 0}

        def _second_fails(cmd, **kwargs):
            idx["n"] += 1
            res = MagicMock()
            res.returncode = 0 if idx["n"] == 1 else 1
            res.stdout = ""
            res.stderr = "Signature Verification Failure"
            return res

        monkeypatch.setattr(pqc_signing.subprocess, "run", _second_fails)
        with pytest.raises(SignatureVerificationError, match="Ed25519"):
            verify_file_signature(artifact, _sample_envelope(payload), _sample_bundle())

    def test_find_openssl_bin_respects_env_override(self, tmp_path, monkeypatch):
        fake_bin = tmp_path / "custom-openssl"
        fake_bin.write_text("#!/bin/sh\necho ML-DSA-87\n")
        fake_bin.chmod(0o755)
        monkeypatch.setenv("OVID_OPENSSL_BIN", str(fake_bin))
        assert find_openssl_bin(require_mldsa87=False) == str(fake_bin)


# ---------------------------------------------------------------------------
# Real OpenSSL 3.5+ roundtrip tests
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not supports_mldsa87(), reason="OpenSSL 3.5+ with ML-DSA-87 required")
class TestRealOpenSslRoundtrip:
    def test_keygen_sign_verify_and_tamper_rejections(self, tmp_path):
        keys_dir = tmp_path / "keys"
        paths = generate_hybrid_keypair(keys_dir, key_id="ovid-release-2026")

        mldsa_key = Path(paths["mldsa87_private_key"])
        ed_key = Path(paths["ed25519_private_key"])
        bundle_path = Path(paths["pubkey_bundle"])

        assert stat.S_IMODE(mldsa_key.stat().st_mode) == 0o600
        assert stat.S_IMODE(ed_key.stat().st_mode) == 0o600
        assert stat.S_IMODE(bundle_path.stat().st_mode) == 0o644
        bundle = json.loads(bundle_path.read_text())
        assert bundle["version"] == 2
        assert bundle["key_id"] == "ovid-release-2026"
        assert bundle["algorithm"] == ALGORITHM

        artifact = tmp_path / "ovid-snapshot-20261212.ndjson.gz"
        artifact.write_bytes(b"real-compressed-snapshot-bytes-1234567890")

        envelope = sign_file(artifact, mldsa_key, ed_key, key_id="ovid-release-2026")
        sig_path = Path(f"{artifact}.sig.json")
        assert sig_path.is_file()
        assert stat.S_IMODE(sig_path.stat().st_mode) == 0o644
        assert envelope["version"] == 2
        assert envelope["filename"] == artifact.name
        assert envelope["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()

        verified = verify_file_signature(artifact, sig_path, bundle_path)
        assert verified["key_id"] == "ovid-release-2026"

        # Tampered metadata fields in v2 envelope rejected
        bad_signed_at = dict(envelope)
        bad_signed_at["signed_at"] = "2026-12-13T00:00:00Z"
        with pytest.raises(SignatureVerificationError):
            verify_file_signature(artifact, bad_signed_at, bundle_path)

        renamed_artifact = tmp_path / "renamed.ndjson.gz"
        renamed_artifact.write_bytes(artifact.read_bytes())
        with pytest.raises(SignatureVerificationError, match="filename mismatch"):
            verify_file_signature(renamed_artifact, sig_path, bundle_path)
        # With allow_filename_mismatch=True, v2 manifest still verifies against original filename
        assert verify_file_signature(
            renamed_artifact, sig_path, bundle_path, allow_filename_mismatch=True
        )["filename"] == artifact.name

        bad_filename_meta = dict(envelope)
        bad_filename_meta["filename"] = renamed_artifact.name
        with pytest.raises(SignatureVerificationError):
            verify_file_signature(renamed_artifact, bad_filename_meta, bundle_path)

        # Multi-key rotation roundtrip with real OpenSSL
        keys_dir_2 = tmp_path / "keys2"
        paths_2 = generate_hybrid_keypair(keys_dir_2, key_id="ovid-release-2027")
        bundle_1 = json.loads(bundle_path.read_text())
        bundle_2 = json.loads(Path(paths_2["pubkey_bundle"]).read_text())
        rotated_bundle = {
            "version": 2,
            "algorithm": ALGORITHM,
            "keys": {
                "ovid-release-2026": {
                    "mldsa87_public_key_pem": bundle_1["mldsa87_public_key_pem"],
                    "ed25519_public_key_pem": bundle_1["ed25519_public_key_pem"],
                },
                "ovid-release-2027": {
                    "mldsa87_public_key_pem": bundle_2["mldsa87_public_key_pem"],
                    "ed25519_public_key_pem": bundle_2["ed25519_public_key_pem"],
                },
            },
        }
        assert verify_file_signature(artifact, sig_path, rotated_bundle)["key_id"] == "ovid-release-2026"
        env_2 = sign_file(
            artifact,
            paths_2["mldsa87_private_key"],
            paths_2["ed25519_private_key"],
            key_id="ovid-release-2027",
            output_path=tmp_path / "v2.sig.json",
        )
        assert verify_file_signature(artifact, env_2, rotated_bundle)["key_id"] == "ovid-release-2027"

        # v1 backward compatibility (raw artifact bytes signed directly)
        bin_path = find_openssl_bin(require_mldsa87=True)
        assert bin_path is not None
        v1_mldsa_sig = tmp_path / "v1.mldsa.sig"
        v1_ed_sig = tmp_path / "v1.ed.sig"
        subprocess.run(
            [bin_path, "pkeyutl", "-sign", "-inkey", str(mldsa_key), "-rawin", "-in", str(artifact), "-out", str(v1_mldsa_sig)],
            check=True,
        )
        subprocess.run(
            [bin_path, "pkeyutl", "-sign", "-inkey", str(ed_key), "-rawin", "-in", str(artifact), "-out", str(v1_ed_sig)],
            check=True,
        )
        v1_env = {
            "version": 1,
            "algorithm": ALGORITHM,
            "key_id": "ovid-release-2026",
            "signed_at": "2026-12-12T00:00:00Z",
            "filename": artifact.name,
            "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            "mldsa87_sig": base64.b64encode(v1_mldsa_sig.read_bytes()).decode("ascii"),
            "ed25519_sig": base64.b64encode(v1_ed_sig.read_bytes()).decode("ascii"),
        }
        assert verify_file_signature(artifact, v1_env, bundle_path)["version"] == 1

        # Tampered payload rejected
        tampered = tmp_path / "tampered.bin"
        tampered.write_bytes(b"real-compressed-snapshot-bytes-123456789X")
        with pytest.raises(SignatureVerificationError):
            verify_file_signature(tampered, sig_path, bundle_path)

        # Tampered mldsa87_sig rejected
        bad_mldsa = dict(envelope)
        raw_mldsa = bytearray(base64.b64decode(bad_mldsa["mldsa87_sig"]))
        raw_mldsa[0] ^= 0xFF
        bad_mldsa["mldsa87_sig"] = base64.b64encode(bytes(raw_mldsa)).decode("ascii")
        with pytest.raises(SignatureVerificationError, match="ML-DSA-87"):
            verify_file_signature(artifact, bad_mldsa, bundle_path)

        # Tampered ed25519_sig rejected
        bad_ed = dict(envelope)
        raw_ed = bytearray(base64.b64decode(bad_ed["ed25519_sig"]))
        raw_ed[0] ^= 0xFF
        bad_ed["ed25519_sig"] = base64.b64encode(bytes(raw_ed)).decode("ascii")
        with pytest.raises(SignatureVerificationError, match="Ed25519"):
            verify_file_signature(artifact, bad_ed, bundle_path)

        # Wrong key_id rejected
        wrong_bundle = dict(bundle)
        wrong_bundle["key_id"] = "other-key-id"
        with pytest.raises(SignatureVerificationError, match="key_id"):
            verify_file_signature(artifact, envelope, wrong_bundle)

    def test_cli_end_to_end(self, tmp_path):
        keys_dir = tmp_path / "cli-keys"
        res_keygen = subprocess.run(
            [sys.executable, str(_CLI_PATH), "keygen", "--out-dir", str(keys_dir), "--key-id", "cli-test-v1"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_keygen.returncode == 0, res_keygen.stderr

        artifact = tmp_path / "release.ndjson.gz"
        artifact.write_bytes(b"cli-test-payload")

        res_sign = subprocess.run(
            [
                sys.executable, str(_CLI_PATH), "sign", str(artifact),
                "--mldsa87-key", str(keys_dir / "mldsa87.key.pem"),
                "--ed25519-key", str(keys_dir / "ed25519.key.pem"),
                "--key-id", "cli-test-v1",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_sign.returncode == 0, res_sign.stderr
        sig_path = Path(f"{artifact}.sig.json")
        assert sig_path.is_file()

        res_verify = subprocess.run(
            [
                sys.executable, str(_CLI_PATH), "verify", str(artifact),
                "--sig", str(sig_path),
                "--pubkey-bundle", str(keys_dir / "pubkey-bundle.json"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_verify.returncode == 0, res_verify.stderr
        assert "Verified" in res_verify.stdout

        # Tamper artifact -> verify exits non-zero with clear stderr
        artifact.write_bytes(b"cli-test-payload-tampered")
        res_bad = subprocess.run(
            [
                sys.executable, str(_CLI_PATH), "verify", str(artifact),
                "--sig", str(sig_path),
                "--pubkey-bundle", str(keys_dir / "pubkey-bundle.json"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_bad.returncode != 0
        assert "error:" in res_bad.stderr

        # CLI --allow-filename-mismatch
        renamed = tmp_path / "renamed-release.ndjson.gz"
        renamed.write_bytes(b"cli-test-payload")
        res_mismatch_fail = subprocess.run(
            [
                sys.executable, str(_CLI_PATH), "verify", str(renamed),
                "--sig", str(sig_path),
                "--pubkey-bundle", str(keys_dir / "pubkey-bundle.json"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_mismatch_fail.returncode != 0
        res_mismatch_ok = subprocess.run(
            [
                sys.executable, str(_CLI_PATH), "verify", str(renamed),
                "--sig", str(sig_path),
                "--pubkey-bundle", str(keys_dir / "pubkey-bundle.json"),
                "--allow-filename-mismatch",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_mismatch_ok.returncode == 0, res_mismatch_ok.stderr


class TestSyncSigUrlAndTlsPolicy:
    def test_build_sig_url_preserves_query_and_fragment(self):
        from scripts.sync import _build_sig_url

        assert (
            _build_sig_url("https://snapshots.oviddb.org/2026/snap.ndjson.gz?token=abc#frag")
            == "https://snapshots.oviddb.org/2026/snap.ndjson.gz.sig.json?token=abc#frag"
        )
        assert (
            _build_sig_url("https://snapshots.oviddb.org/2026/snap.ndjson.gz")
            == "https://snapshots.oviddb.org/2026/snap.ndjson.gz.sig.json"
        )
