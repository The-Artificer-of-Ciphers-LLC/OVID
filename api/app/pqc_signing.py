"""Hybrid post-quantum + classical file signing and verification (ADR-0002).

Combines ML-DSA-87 (FIPS 204) and Ed25519 (RFC 8032) via OpenSSL 3.5+ CLI
using 100% Python stdlib so standalone release tooling and mirror bootstrap
verification work without FastAPI or SQLAlchemy dependencies.
"""

from __future__ import annotations

import base64
import binascii
import functools
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALGORITHM = "ML-DSA-87+Ed25519"
ENVELOPE_VERSION = 1
DEFAULT_KEY_ID = "ovid-signing-v1"

_HASH_CHUNK_SIZE = 1024 * 1024
_OPENSSL_CANDIDATE_PATHS = (
    "/opt/homebrew/opt/openssl@3/bin/openssl",
    "/usr/local/opt/openssl@3/bin/openssl",
)


class PqcSigningError(RuntimeError):
    """Base error for hybrid PQC signing and verification."""


class PqcUnavailableError(PqcSigningError):
    """Raised when OpenSSL 3.5+ with ML-DSA-87 support is unavailable."""


class SignatureVerificationError(PqcSigningError):
    """Raised when a hybrid signature envelope fails verification."""


@functools.lru_cache(maxsize=16)
def _probe_mldsa87(resolved_bin: str) -> bool:
    """Return True if *resolved_bin* advertises ML-DSA-87 signature support."""
    try:
        result = subprocess.run(
            [resolved_bin, "list", "-signature-algorithms"],
            capture_output=True,
            text=True,
            shell=False,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        return False
    return "ml-dsa-87" in result.stdout.lower()


def _is_executable_file(path: str) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def supports_mldsa87(openssl_bin: str | None = None) -> bool:
    """Return True if the resolved OpenSSL binary supports ML-DSA-87."""
    if openssl_bin is None:
        return find_openssl_bin(require_mldsa87=True) is not None
    candidate = shutil.which(openssl_bin) or openssl_bin
    if not _is_executable_file(candidate):
        return False
    return _probe_mldsa87(os.path.realpath(candidate))


def find_openssl_bin(require_mldsa87: bool = True) -> str | None:
    """Discover an OpenSSL binary in precedence order.

    Order: ``OVID_OPENSSL_BIN`` env var, ``shutil.which("openssl")``,
    ``/opt/homebrew/opt/openssl@3/bin/openssl``,
    ``/usr/local/opt/openssl@3/bin/openssl``.
    """
    candidates: list[str] = []
    env_bin = os.environ.get("OVID_OPENSSL_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)
    which_bin = shutil.which("openssl")
    if which_bin:
        candidates.append(which_bin)
    candidates.extend(_OPENSSL_CANDIDATE_PATHS)

    seen: set[str] = set()
    for candidate in candidates:
        resolved = shutil.which(candidate) or candidate
        if not resolved or resolved in seen:
            continue
        seen.add(resolved)
        if not _is_executable_file(resolved):
            continue
        if not require_mldsa87 or _probe_mldsa87(os.path.realpath(resolved)):
            return resolved
    return None


def _require_openssl(openssl_bin: str | None) -> str:
    bin_path = openssl_bin or find_openssl_bin(require_mldsa87=True)
    if not bin_path or not supports_mldsa87(bin_path):
        raise PqcUnavailableError(
            "OpenSSL 3.5+ with ML-DSA-87 support is required "
            "(set OVID_OPENSSL_BIN or install openssl >= 3.5)"
        )
    return bin_path


def _run_openssl(args: list[str], error_cls: type[PqcSigningError], context: str) -> None:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            shell=False,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise error_cls(f"{context}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise error_cls(f"{context} (exit {result.returncode}): {detail}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_json(dest: Path, payload: dict[str, Any]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def generate_hybrid_keypair(
    out_dir: str | Path,
    key_id: str = DEFAULT_KEY_ID,
    openssl_bin: str | None = None,
) -> dict[str, str]:
    """Generate an ML-DSA-87 + Ed25519 keypair and pubkey-bundle.json in *out_dir*."""
    bin_path = _require_openssl(openssl_bin)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    mldsa_key = out_path / "mldsa87.key.pem"
    ed_key = out_path / "ed25519.key.pem"
    mldsa_pub = out_path / "mldsa87.pub.pem"
    ed_pub = out_path / "ed25519.pub.pem"
    bundle_path = out_path / "pubkey-bundle.json"

    _run_openssl(
        [bin_path, "genpkey", "-algorithm", "ML-DSA-87", "-out", str(mldsa_key)],
        PqcSigningError,
        "failed to generate ML-DSA-87 private key",
    )
    os.chmod(mldsa_key, 0o600)

    _run_openssl(
        [bin_path, "genpkey", "-algorithm", "Ed25519", "-out", str(ed_key)],
        PqcSigningError,
        "failed to generate Ed25519 private key",
    )
    os.chmod(ed_key, 0o600)

    _run_openssl(
        [bin_path, "pkey", "-in", str(mldsa_key), "-pubout", "-out", str(mldsa_pub)],
        PqcSigningError,
        "failed to extract ML-DSA-87 public key",
    )
    _run_openssl(
        [bin_path, "pkey", "-in", str(ed_key), "-pubout", "-out", str(ed_pub)],
        PqcSigningError,
        "failed to extract Ed25519 public key",
    )

    bundle = {
        "version": ENVELOPE_VERSION,
        "key_id": key_id,
        "algorithm": ALGORITHM,
        "mldsa87_public_key_pem": mldsa_pub.read_text(encoding="utf-8"),
        "ed25519_public_key_pem": ed_pub.read_text(encoding="utf-8"),
    }
    _atomic_write_json(bundle_path, bundle)

    return {
        "mldsa87_private_key": str(mldsa_key),
        "ed25519_private_key": str(ed_key),
        "mldsa87_public_key": str(mldsa_pub),
        "ed25519_public_key": str(ed_pub),
        "pubkey_bundle": str(bundle_path),
    }


def sign_file(
    file_path: str | Path,
    mldsa87_key_path: str | Path,
    ed25519_key_path: str | Path,
    key_id: str = DEFAULT_KEY_ID,
    output_path: str | Path | None = None,
    openssl_bin: str | None = None,
) -> dict[str, Any]:
    """Sign *file_path* with both ML-DSA-87 and Ed25519 and write a detached .sig.json."""
    bin_path = _require_openssl(openssl_bin)

    target = Path(file_path)
    mldsa_key = Path(mldsa87_key_path)
    ed_key = Path(ed25519_key_path)
    for required, label in (
        (target, "artifact file"),
        (mldsa_key, "ML-DSA-87 private key"),
        (ed_key, "Ed25519 private key"),
    ):
        if not required.is_file():
            raise PqcSigningError(f"missing {label}: {required}")

    sha256_hex = _sha256_file(target)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        mldsa_sig_path = tmp / "mldsa87.sig"
        ed_sig_path = tmp / "ed25519.sig"

        _run_openssl(
            [
                bin_path, "pkeyutl", "-sign",
                "-inkey", str(mldsa_key),
                "-rawin",
                "-in", str(target),
                "-out", str(mldsa_sig_path),
            ],
            PqcSigningError,
            "ML-DSA-87 signing failed",
        )
        _run_openssl(
            [
                bin_path, "pkeyutl", "-sign",
                "-inkey", str(ed_key),
                "-rawin",
                "-in", str(target),
                "-out", str(ed_sig_path),
            ],
            PqcSigningError,
            "Ed25519 signing failed",
        )

        mldsa87_b64 = base64.b64encode(mldsa_sig_path.read_bytes()).decode("ascii")
        ed25519_b64 = base64.b64encode(ed_sig_path.read_bytes()).decode("ascii")

    envelope: dict[str, Any] = {
        "version": ENVELOPE_VERSION,
        "algorithm": ALGORITHM,
        "key_id": key_id,
        "signed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "filename": target.name,
        "sha256": sha256_hex,
        "mldsa87_sig": mldsa87_b64,
        "ed25519_sig": ed25519_b64,
    }

    dest = Path(output_path) if output_path is not None else Path(f"{target}.sig.json")
    _atomic_write_json(dest, envelope)
    return envelope


def _load_json_dict(source: str | Path | dict[str, Any], label: str) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    try:
        raw = Path(source).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SignatureVerificationError(f"invalid {label}: {exc}") from exc
    if not isinstance(data, dict):
        raise SignatureVerificationError(f"{label} must be a JSON object")
    return data


def _decode_b64_sig(value: Any, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise SignatureVerificationError(f"missing or invalid signature field: {field}")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError, binascii.Error) as exc:
        raise SignatureVerificationError(f"invalid base64 in {field}: {exc}") from exc
    if not raw:
        raise SignatureVerificationError(f"empty signature in {field}")
    return raw


def verify_file_signature(
    file_path: str | Path,
    sig_path_or_dict: str | Path | dict[str, Any],
    pubkey_bundle_path_or_dict: str | Path | dict[str, Any],
    openssl_bin: str | None = None,
) -> dict[str, Any]:
    """Verify a detached hybrid signature envelope against *file_path* raw bytes.

    Validates envelope metadata, SHA-256 digest, and BOTH ML-DSA-87 and Ed25519
    signatures. Never downgrades to single-algorithm verification.
    """
    target = Path(file_path)
    if not target.is_file():
        raise SignatureVerificationError(f"artifact file not found: {target}")

    sig = _load_json_dict(sig_path_or_dict, "signature envelope")
    bundle = _load_json_dict(pubkey_bundle_path_or_dict, "public key bundle")

    version = sig.get("version")
    if isinstance(version, bool) or version != ENVELOPE_VERSION:
        raise SignatureVerificationError(f"unsupported signature version: {version!r}")

    if sig.get("algorithm") != ALGORITHM:
        raise SignatureVerificationError(
            f"unsupported signature algorithm: {sig.get('algorithm')!r}"
        )

    if "version" in bundle:
        b_ver = bundle.get("version")
        if isinstance(b_ver, bool) or b_ver != ENVELOPE_VERSION:
            raise SignatureVerificationError(f"unsupported bundle version: {b_ver!r}")

    if "algorithm" in bundle and bundle.get("algorithm") != ALGORITHM:
        raise SignatureVerificationError(
            f"unsupported bundle algorithm: {bundle.get('algorithm')!r}"
        )

    bundle_key_id = bundle.get("key_id")
    if bundle_key_id is not None and sig.get("key_id") != bundle_key_id:
        raise SignatureVerificationError(
            f"key_id mismatch: envelope={sig.get('key_id')!r} bundle={bundle_key_id!r}"
        )

    expected_sha256 = sig.get("sha256")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise SignatureVerificationError("missing or malformed sha256 in signature envelope")
    actual_sha256 = _sha256_file(target)
    if not hmac.compare_digest(actual_sha256, expected_sha256):
        raise SignatureVerificationError(
            f"sha256 mismatch: expected={expected_sha256} actual={actual_sha256}"
        )

    mldsa_sig_bytes = _decode_b64_sig(sig.get("mldsa87_sig"), "mldsa87_sig")
    ed_sig_bytes = _decode_b64_sig(sig.get("ed25519_sig"), "ed25519_sig")

    mldsa_pub_pem = bundle.get("mldsa87_public_key_pem")
    ed_pub_pem = bundle.get("ed25519_public_key_pem")
    if not isinstance(mldsa_pub_pem, str) or not mldsa_pub_pem.strip():
        raise SignatureVerificationError("missing mldsa87_public_key_pem in bundle")
    if not isinstance(ed_pub_pem, str) or not ed_pub_pem.strip():
        raise SignatureVerificationError("missing ed25519_public_key_pem in bundle")

    bin_path = _require_openssl(openssl_bin)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        mldsa_pub_path = tmp / "mldsa87.pub.pem"
        ed_pub_path = tmp / "ed25519.pub.pem"
        mldsa_sig_path = tmp / "mldsa87.sig"
        ed_sig_path = tmp / "ed25519.sig"

        mldsa_pub_path.write_text(mldsa_pub_pem, encoding="utf-8")
        ed_pub_path.write_text(ed_pub_pem, encoding="utf-8")
        mldsa_sig_path.write_bytes(mldsa_sig_bytes)
        ed_sig_path.write_bytes(ed_sig_bytes)

        _run_openssl(
            [
                bin_path, "pkeyutl", "-verify",
                "-pubin", "-inkey", str(mldsa_pub_path),
                "-rawin",
                "-in", str(target),
                "-sigfile", str(mldsa_sig_path),
            ],
            SignatureVerificationError,
            "ML-DSA-87 signature verification failed",
        )
        _run_openssl(
            [
                bin_path, "pkeyutl", "-verify",
                "-pubin", "-inkey", str(ed_pub_path),
                "-rawin",
                "-in", str(target),
                "-sigfile", str(ed_sig_path),
            ],
            SignatureVerificationError,
            "Ed25519 signature verification failed",
        )

    return sig
