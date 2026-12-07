# Contributing to OVID

Thank you for contributing to OVID! See [docs/contributing.md](docs/contributing.md) for the full developer and hardware-testing guide, and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for community standards.

## Quick Setup

- **API**: `PYTHONPATH=api pytest api/tests -q`
- **Client (`ovid-client`)**: `pytest ovid-client/tests -q`
- **Web UI**: `cd web && npm test`
- **Docs**: `mkdocs build --strict`

All contributions are licensed under `AGPL-3.0-or-later` (code) and `CC0-1.0` (disc metadata).
