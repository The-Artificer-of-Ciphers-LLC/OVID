"""AES-256-GCM symmetric encryption for DB-stored OAuth secrets (ADR-0002 / PQC-04)."""

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.auth.config import SECRET_KEY

_PREFIX = "enc:v1:"
_HKDF_SALT = b"ovid-secret-encryption-v1"
_HKDF_INFO = b"aes-256-gcm"


def _derive_key() -> bytes:
    """Derive a 256-bit AES-GCM key via HKDF-SHA384."""
    master = (os.environ.get("OVID_ENCRYPTION_KEY") or SECRET_KEY).encode("utf-8")
    return HKDF(
        algorithm=hashes.SHA384(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    ).derive(master)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret string using AES-256-GCM with a random 96-bit nonce."""
    if plaintext.startswith(_PREFIX):
        return plaintext
    nonce = os.urandom(12)
    ct = AESGCM(_derive_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    token = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{_PREFIX}{token}"


def decrypt_secret(value: str) -> str:
    """Decrypt an ``enc:v1:`` secret, or pass through legacy plaintext rows."""
    if not value.startswith(_PREFIX):
        return value
    raw = base64.urlsafe_b64decode(value[len(_PREFIX) :].encode("ascii"))
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_derive_key()).decrypt(nonce, ct, None).decode("utf-8")
