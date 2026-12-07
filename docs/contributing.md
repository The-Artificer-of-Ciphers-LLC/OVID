# How to contribute to OVID

OVID is community-driven — every disc submission and code contribution improves the catalog for everyone.

## Ways to Contribute

### 1. Submit or confirm disc metadata

New submissions start as `unverified`. When a second distinct contributor submits matching disc structure, the entry promotes automatically to `verified` (proof of possession). See [How to submit discs to OVID](submitting-discs.md) and [About Verification and Moderation](moderation.md).

### 2. Authenticate the CLI (`ovid login`)

To submit discs from the CLI, authenticate via OAuth (`GitHub`, `Google`, `Apple`, or `Mastodon`):

```bash
ovid login
```

`ovid login` stores your JWT securely in `~/.config/ovid/config.toml` (`0600`). You can also pass `--token` or export `OVID_TOKEN` (see [CLI Reference](cli-reference.md)).

### 3. Contribute code

1. Set up your environment using [How to set up a local OVID development environment](getting-started-dev.md) (**Python 3.11+** and **Node 24+**).
2. Fork the repository and create a branch from `main`.
3. Follow PEP 8 with type hints and docstrings for public functions/classes.
4. Run all test suites (`ovid-client/tests`, `api/tests`, `tests/`, `arm/tests`, and `web` Vitest) before opening a Pull Request against `main`.

### 4. Manual pre-release verification (Blu-ray / UHD)

Automated CI cannot exercise physical optical drives. Before tagging a release that touches Blu-ray/UHD fingerprinting, run the real-disc determinism suite across at least two physical drives (Linux and macOS):

```bash
cd ovid-client
OVID_TEST_DISC_PATH=/path/to/drive1 \
OVID_TEST_DISC_PATH_2=/path/to/drive2 \
python -m pytest tests/test_bd_real_disc.py -v -m real_disc
```

### 5. Report issues or export CC0 data

- Open bugs or feature requests on [GitHub Issues](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/issues) or discuss ideas in [GitHub Discussions](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/discussions).
- To export or mirror the CC0 catalog, see [How to self-host an OVID mirror](self-hosting.md) and [Data Dump Format Reference](dump-format.md).
- By contributing disc metadata, you agree to the [CC0 1.0 Public Domain dedication](data-license.md). Be respectful and constructive in all interactions.
