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
ENVELOPE_VERSION = 2
SUPPORTED_ENVELOPE_VERSIONS = (1, 2)
DEFAULT_KEY_ID = "ovid-release-v1"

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


def _atomic_write_json(dest: Path, payload: dict[str, Any], mode: int = 0o644) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _validate_manifest_field(field_name: str, value: Any, error_cls: type[PqcSigningError]) -> str:
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise error_cls(f"missing or invalid {field_name}")
    return value


def _build_v2_manifest(
    *,
    algorithm: str,
    key_id: str,
    filename: str,
    sha256_hex: str,
    signed_at: str,
    error_cls: type[PqcSigningError] = SignatureVerificationError,
) -> bytes:
    """Build the domain-separated canonical v2 manifest bytes."""
    alg = _validate_manifest_field("algorithm", algorithm, error_cls)
    kid = _validate_manifest_field("key_id", key_id, error_cls)
    fname = _validate_manifest_field("filename", filename, error_cls)
    digest = _validate_manifest_field("sha256", sha256_hex, error_cls)
    ts = _validate_manifest_field("signed_at", signed_at, error_cls)
    manifest = (
        "OVID-PQC-SIG-V2\n"
        "version=2\n"
        f"algorithm={alg}\n"
        f"key_id={kid}\n"
        f"filename={fname}\n"
        f"sha256={digest}\n"
        f"signed_at={ts}\n"
    )
    return manifest.encode("utf-8")


def _parse_iso8601_utc(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise SignatureVerificationError(f"invalid {label}: {value!r}")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise SignatureVerificationError(f"invalid {label}: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def generate_hybrid_keypair(
    out_dir: str | Path,
    key_id: str = DEFAULT_KEY_ID,
    openssl_bin: str | None = None,
) -> dict[str, str]:
    """Generate an ML-DSA-87 + Ed25519 keypair and pubkey-bundle.json in *out_dir*."""
    _validate_manifest_field("key_id", key_id, PqcSigningError)
    bin_path = _require_openssl(openssl_bin)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    mldsa_key = out_path / "mldsa87.key.pem"
    ed_key = out_path / "ed25519.key.pem"
    mldsa_pub = out_path / "mldsa87.pub.pem"
    ed_pub = out_path / "ed25519.pub.pem"
    bundle_path = out_path / "pubkey-bundle.json"

    with tempfile.TemporaryDirectory(prefix=".keygen-", dir=str(out_path)) as tmpdir:
        os.chmod(tmpdir, 0o700)
        tmp = Path(tmpdir)
        tmp_mldsa_key = tmp / "mldsa87.key.pem"
        tmp_ed_key = tmp / "ed25519.key.pem"
        tmp_mldsa_pub = tmp / "mldsa87.pub.pem"
        tmp_ed_pub = tmp / "ed25519.pub.pem"

        _run_openssl(
            [bin_path, "genpkey", "-algorithm", "ML-DSA-87", "-out", str(tmp_mldsa_key)],
            PqcSigningError,
            "failed to generate ML-DSA-87 private key",
        )
        os.chmod(tmp_mldsa_key, 0o600)

        _run_openssl(
            [bin_path, "genpkey", "-algorithm", "Ed25519", "-out", str(tmp_ed_key)],
            PqcSigningError,
            "failed to generate Ed25519 private key",
        )
        os.chmod(tmp_ed_key, 0o600)

        _run_openssl(
            [bin_path, "pkey", "-in", str(tmp_mldsa_key), "-pubout", "-out", str(tmp_mldsa_pub)],
            PqcSigningError,
            "failed to extract ML-DSA-87 public key",
        )
        os.chmod(tmp_mldsa_pub, 0o644)

        _run_openssl(
            [bin_path, "pkey", "-in", str(tmp_ed_key), "-pubout", "-out", str(tmp_ed_pub)],
            PqcSigningError,
            "failed to extract Ed25519 public key",
        )
        os.chmod(tmp_ed_pub, 0o644)

        bundle = {
            "version": ENVELOPE_VERSION,
            "key_id": key_id,
            "algorithm": ALGORITHM,
            "mldsa87_public_key_pem": tmp_mldsa_pub.read_text(encoding="utf-8"),
            "ed25519_public_key_pem": tmp_ed_pub.read_text(encoding="utf-8"),
        }

        os.replace(tmp_mldsa_key, mldsa_key)
        os.replace(tmp_ed_key, ed_key)
        os.replace(tmp_mldsa_pub, mldsa_pub)
        os.replace(tmp_ed_pub, ed_pub)

    _atomic_write_json(bundle_path, bundle, mode=0o644)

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
    """Sign *file_path* metadata+digest (v2 manifest) with ML-DSA-87 and Ed25519."""
    _validate_manifest_field("key_id", key_id, PqcSigningError)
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
    signed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_bytes = _build_v2_manifest(
        algorithm=ALGORITHM,
        key_id=key_id,
        filename=target.name,
        sha256_hex=sha256_hex,
        signed_at=signed_at,
        error_cls=PqcSigningError,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        manifest_path = tmp / "manifest.txt"
        manifest_path.write_bytes(manifest_bytes)
        mldsa_sig_path = tmp / "mldsa87.sig"
        ed_sig_path = tmp / "ed25519.sig"

        _run_openssl(
            [
                bin_path, "pkeyutl", "-sign",
                "-inkey", str(mldsa_key),
                "-rawin",
                "-in", str(manifest_path),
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
                "-in", str(manifest_path),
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
        "signed_at": signed_at,
        "filename": target.name,
        "sha256": sha256_hex,
        "mldsa87_sig": mldsa87_b64,
        "ed25519_sig": ed25519_b64,
    }

    dest = Path(output_path) if output_path is not None else Path(f"{target}.sig.json")
    _atomic_write_json(dest, envelope, mode=0o644)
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


def _resolve_bundle_keys(bundle: dict[str, Any], key_id: str) -> tuple[str, str]:
    """Resolve (mldsa87_pub_pem, ed25519_pub_pem) from single-key or multi-key bundle."""
    if "version" in bundle:
        b_ver = bundle.get("version")
        if isinstance(b_ver, bool) or b_ver not in SUPPORTED_ENVELOPE_VERSIONS:
            raise SignatureVerificationError(f"unsupported bundle version: {b_ver!r}")

    if "algorithm" in bundle and bundle.get("algorithm") != ALGORITHM:
        raise SignatureVerificationError(
            f"unsupported bundle algorithm: {bundle.get('algorithm')!r}"
        )

    entry: dict[str, Any]
    if "keys" in bundle:
        keys_map = bundle.get("keys")
        if not isinstance(keys_map, dict):
            raise SignatureVerificationError("bundle 'keys' must be a JSON object")
        raw_entry = keys_map.get(key_id)
        if not isinstance(raw_entry, dict):
            raise SignatureVerificationError(f"key_id {key_id!r} not found in bundle")
        entry = raw_entry
        if "algorithm" in entry and entry.get("algorithm") != ALGORITHM:
            raise SignatureVerificationError(
                f"unsupported key algorithm for {key_id!r}: {entry.get('algorithm')!r}"
            )
    else:
        bundle_key_id = bundle.get("key_id")
        if not isinstance(bundle_key_id, str) or not bundle_key_id.strip():
            raise SignatureVerificationError("missing or empty key_id in public key bundle")
        if key_id != bundle_key_id:
            raise SignatureVerificationError(
                f"key_id mismatch: envelope={key_id!r} bundle={bundle_key_id!r}"
            )
        entry = bundle

    if entry.get("revoked"):
        raise SignatureVerificationError(f"key_id {key_id!r} is revoked")

    not_after = entry.get("not_after")
    if not_after is not None:
        expiry = _parse_iso8601_utc(not_after, f"not_after for key_id {key_id!r}")
        if expiry <= datetime.now(timezone.utc):
            raise SignatureVerificationError(
                f"key_id {key_id!r} is expired (not_after={not_after})"
            )

    mldsa_pub_pem = entry.get("mldsa87_public_key_pem")
    ed_pub_pem = entry.get("ed25519_public_key_pem")
    if not isinstance(mldsa_pub_pem, str) or not mldsa_pub_pem.strip():
        raise SignatureVerificationError("missing mldsa87_public_key_pem in bundle")
    if not isinstance(ed_pub_pem, str) or not ed_pub_pem.strip():
        raise SignatureVerificationError("missing ed25519_public_key_pem in bundle")

    return mldsa_pub_pem, ed_pub_pem


def verify_file_signature(
    file_path: str | Path,
    sig_path_or_dict: str | Path | dict[str, Any],
    pubkey_bundle_path_or_dict: str | Path | dict[str, Any],
    openssl_bin: str | None = None,
    allow_filename_mismatch: bool = False,
) -> dict[str, Any]:
    """Verify a detached hybrid signature envelope (v1 or v2) against *file_path*.

    Validates envelope metadata, SHA-256 digest, and BOTH ML-DSA-87 and Ed25519
    signatures. Never downgrades to single-algorithm verification.
    """
    target = Path(file_path)
    if not target.is_file():
        raise SignatureVerificationError(f"artifact file not found: {target}")

    sig = _load_json_dict(sig_path_or_dict, "signature envelope")
    bundle = _load_json_dict(pubkey_bundle_path_or_dict, "public key bundle")

    version = sig.get("version")
    if isinstance(version, bool) or version not in SUPPORTED_ENVELOPE_VERSIONS:
        raise SignatureVerificationError(f"unsupported signature version: {version!r}")

    if sig.get("algorithm") != ALGORITHM:
        raise SignatureVerificationError(
            f"unsupported signature algorithm: {sig.get('algorithm')!r}"
        )

    key_id = sig.get("key_id")
    if not isinstance(key_id, str) or not key_id.strip():
        raise SignatureVerificationError("missing or empty key_id in signature envelope")

    mldsa_pub_pem, ed_pub_pem = _resolve_bundle_keys(bundle, key_id)

    expected_sha256 = sig.get("sha256")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise SignatureVerificationError("missing or malformed sha256 in signature envelope")
    actual_sha256 = _sha256_file(target)
    if not hmac.compare_digest(actual_sha256, expected_sha256):
        raise SignatureVerificationError(
            f"sha256 mismatch: expected={expected_sha256} actual={actual_sha256}"
        )

    manifest_bytes: bytes | None = None
    if version == 2:
        filename = sig.get("filename")
        if not isinstance(filename, str) or not filename.strip():
            raise SignatureVerificationError("missing or empty filename in signature envelope")
        if not allow_filename_mismatch and filename != target.name:
            raise SignatureVerificationError(
                f"filename mismatch: envelope={filename!r} target={target.name!r}"
            )
        manifest_bytes = _build_v2_manifest(
            algorithm=ALGORITHM,
            key_id=key_id,
            filename=filename,
            sha256_hex=expected_sha256,
            signed_at=sig.get("signed_at"),
            error_cls=SignatureVerificationError,
        )

    mldsa_sig_bytes = _decode_b64_sig(sig.get("mldsa87_sig"), "mldsa87_sig")
    ed_sig_bytes = _decode_b64_sig(sig.get("ed25519_sig"), "ed25519_sig")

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

        if manifest_bytes is not None:
            signed_input_path = tmp / "manifest.txt"
            signed_input_path.write_bytes(manifest_bytes)
        else:
            signed_input_path = target

        _run_openssl(
            [
                bin_path, "pkeyutl", "-verify",
                "-pubin", "-inkey", str(mldsa_pub_path),
                "-rawin",
                "-in", str(signed_input_path),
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
                "-in", str(signed_input_path),
                "-sigfile", str(ed_sig_path),
            ],
            SignatureVerificationError,
            "Ed25519 signature verification failed",
        )

    return sig
