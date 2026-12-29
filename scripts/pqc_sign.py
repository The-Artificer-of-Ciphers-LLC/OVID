#!/usr/bin/env python3
"""Standalone CLI for hybrid ML-DSA-87 + Ed25519 release signing (ADR-0002)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_repo_root = Path(__file__).resolve().parent.parent
_api_root = _repo_root / "api"
if str(_api_root) not in sys.path:
    sys.path.insert(0, str(_api_root))

from app.pqc_signing import (  # noqa: E402
    DEFAULT_KEY_ID,
    PqcSigningError,
    generate_hybrid_keypair,
    sign_file,
    verify_file_signature,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="OVID hybrid ML-DSA-87 + Ed25519 signing tool"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_keygen = sub.add_parser("keygen", help="Generate a hybrid ML-DSA-87 + Ed25519 keypair")
    p_keygen.add_argument("--out-dir", required=True, help="Output directory for keys and pubkey-bundle.json")
    p_keygen.add_argument("--key-id", default=DEFAULT_KEY_ID, help=f"Key ID (default: {DEFAULT_KEY_ID})")

    p_sign = sub.add_parser("sign", help="Sign a file with ML-DSA-87 + Ed25519")
    p_sign.add_argument("file", help="Path to artifact file to sign")
    p_sign.add_argument("--mldsa87-key", required=True, help="Path to ML-DSA-87 private key PEM")
    p_sign.add_argument("--ed25519-key", required=True, help="Path to Ed25519 private key PEM")
    p_sign.add_argument("--key-id", default=DEFAULT_KEY_ID, help=f"Key ID (default: {DEFAULT_KEY_ID})")
    p_sign.add_argument("--output", default=None, help="Output .sig.json path (default: <file>.sig.json)")

    p_verify = sub.add_parser("verify", help="Verify a detached .sig.json against a file")
    p_verify.add_argument("file", help="Path to artifact file to verify")
    p_verify.add_argument("--sig", required=True, help="Path to .sig.json envelope")
    p_verify.add_argument("--pubkey-bundle", required=True, help="Path to pubkey-bundle.json")
    p_verify.add_argument(
        "--allow-filename-mismatch",
        action="store_true",
        help="Allow envelope filename to differ from target file basename",
    )

    args = parser.parse_args(argv)

    try:
        if args.command == "keygen":
            paths = generate_hybrid_keypair(args.out_dir, key_id=args.key_id)
            print(json.dumps(paths, indent=2))
            return 0
        if args.command == "sign":
            envelope = sign_file(
                args.file,
                args.mldsa87_key,
                args.ed25519_key,
                key_id=args.key_id,
                output_path=args.output,
            )
            print(json.dumps(envelope, indent=2))
            return 0
        if args.command == "verify":
            envelope = verify_file_signature(
                args.file,
                args.sig,
                args.pubkey_bundle,
                allow_filename_mismatch=args.allow_filename_mismatch,
            )
            print(
                f"Verified {args.file} (key_id={envelope.get('key_id')}, "
                f"algorithm={envelope.get('algorithm')}, version={envelope.get('version')})"
            )
            return 0
    except PqcSigningError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
