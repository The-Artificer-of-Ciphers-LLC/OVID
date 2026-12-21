# OVID ARM (Automatic Ripping Machine)

[OVID ARM](https://oviddb.org) is a pre-baked container image combining the
[Automatic Ripping Machine (ARM)](https://github.com/automatic-ripping-machine/automatic-ripping-machine)
with [OVID](https://github.com/The-Artificer-of-Ciphers-LLC/OVID) optical disc
fingerprinting and metadata lookup/registration.

## Features

- **Zero-touch OVID integration**: Pre-installed `ovid-client` and `ovid-arm`
  packages with ARM's `identify.py` shim configured at image build time.
- **Deterministic disc identification**: Looks up DVD/Blu-ray/UHD disc
  fingerprints against `https://api.oviddb.org` before falling back to ARM's
  native identification.
- **Community contribution**: Supports `register`, `auto`, and `off` submission
  modes with persistent state stored in `/home/arm/ovid/state`.

## TrueNAS SCALE Notes

- Default user/group IDs are `568:568` (`apps`), matching TrueNAS SCALE dataset
  permissions.
- Pass through your optical drive devices (e.g. `/dev/sr0` and `/dev/sg0` or
  `/dev/sg1`) in **OVID & ARM Configuration -> Devices**.
- Configure an optional **OVID API Token** if you want to submit new disc
  fingerprints to OVID.
