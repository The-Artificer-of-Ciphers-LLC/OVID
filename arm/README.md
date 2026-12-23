# ovid-arm

OVID integration, CLI, and installer for the [Automatic Ripping Machine (ARM)](https://github.com/automatic-ripping-machine/automatic-ripping-machine).

`ovid-arm` hooks into ARM's disc identification and post-rip pipeline to fingerprint optical discs via OVID, resolve titles/episodes/extras, rename ripped files, and queue unrecognized discs for submission.

## Installation

```bash
pip install ovid-arm
```

Or install the wheel from [GitHub Releases](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases), which pulls in `ovid-client` from PyPI:

```bash
pip install https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/download/v0.5.2/ovid_arm-0.5.2-py3-none-any.whl
```

## CLI Subcommands (`ovid-arm`)

- `ovid-arm doctor` — Check `ovid-client`, `libdvdread`, OVID API health/token, ARM hook status, and state directory.
- `ovid-arm install` — Install the OVID identification shim and post-rip hook into ARM (bare-metal or Docker staging).
- `ovid-arm uninstall` — Restore the original ARM `identify.py` and remove OVID hooks.
- `ovid-arm lookup <device>` — Fingerprint a disc or directory and look it up in OVID.
- `ovid-arm rename <rip-dir>` — Rename ripped `.mkv` files according to an OVID manifest.
- `ovid-arm pending` — List, submit, or clear unrecognized discs queued during ripping (`list`, `submit`, `clear`).

## Documentation

Full setup, Docker Compose, and workflow documentation is available at:
<https://the-artificer-of-ciphers-llc.github.io/OVID/arm-integration/>
