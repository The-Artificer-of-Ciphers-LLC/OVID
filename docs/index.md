# OVID — Open Video Disc Identification Database

OVID (`v0.5.2`) is an open, community-driven database of optical disc fingerprints (DVD, Blu-ray, and 4K UHD). It lets media software identify discs by structure, retrieve metadata, and integrate with tools like [ARM](arm-integration.md).

All disc metadata is released under [CC0 1.0 Universal](data-license.md) — free to use, mirror, and redistribute.

---

## Start Here

- **New to OVID?** Follow the [Tutorial: Run OVID locally with Docker Compose](docker-quickstart.md).
- **Using ARM (Automatic Ripping Machine)?** Follow the [Tutorial: Identify your first disc in ARM with OVID](arm-quickstart.md), deploy with [Docker Compose on Linux](arm-docker.md) or on [TrueNAS SCALE](arm-truenas-scale.md), see [How to integrate OVID with ARM](arm-integration.md), and consult the [`ovid-arm` CLI & Configuration Reference](ovid-arm-reference.md).
- **Want to submit discs or map TV series?** [How to install `ovid-client`](installation.md), [How to submit discs to OVID](submitting-discs.md), and [How to map TV series episodes](tv-series.md).
- **Building with JavaScript or TypeScript?** Use the [`@oviddb/client` SDK](js-client-reference.md).
- **Running a mirror or federated node?** [How to self-host an OVID mirror](self-hosting.md) or [How to run a federated node](federation.md).
- **Hosting OVID in the cloud?** Follow [How to deploy OVID on Kubernetes](kubernetes-deployment.md).
- **Community governance & security (`v0.4.0`):** Explore [community voting on disputed entries](moderation.md) ([ADR-0003](adr/0003-community-edit-voting.md)) and [Tier-2 Post-Quantum Cryptography](post-quantum-security.md) ([ADR-0002](adr/0002-post-quantum-cryptography-posture.md)).

---

## Documentation Map (Diátaxis)

| Need | Guides |
|---|---|
| **Tutorials** *(learning by doing)* | [Run OVID locally with Docker Compose](docker-quickstart.md) · [Identify your first disc in ARM with OVID](arm-quickstart.md) |
| **How-to Guides** *(task recipes)* | [Install `ovid-client`](installation.md) · [Submit discs](submitting-discs.md) · [Map TV series episodes](tv-series.md) · [Use the Web UI](web-guide.md) · [Integrate with ARM](arm-integration.md) · [Run OVID + ARM with Docker Compose](arm-docker.md) · [Deploy OVID + ARM on TrueNAS SCALE](arm-truenas-scale.md) · [Self-host a mirror](self-hosting.md) · [Run a federated node](federation.md) · [Configure OAuth & auth](auth-setup.md) · [Enable Sign in with Apple](apple-signin-setup.md) · [Deploy to production](deployment.md) · [Deploy on Kubernetes](kubernetes-deployment.md) · [Set up a dev environment](getting-started-dev.md) · [Contribute](contributing.md) · [Release checklist](release-checklist.md) |
| **Reference** *(specifications & schemas)* | [REST API Reference](api-reference.md) · [CLI Reference (`ovid-client`)](cli-reference.md) · [JS/TS SDK (`@oviddb/client`)](js-client-reference.md) · [ARM Plugin (`ovid-arm`)](ovid-arm-reference.md) · [Disc Fingerprint Spec](fingerprint-spec.md) · [Sync Protocol v1 Spec](sync-spec.md) · [Data Dump Format](dump-format.md) |
| **Explanation** *(concepts, policy & ADRs)* | [Verification & Moderation](moderation.md) · [Post-Quantum Security Posture](post-quantum-security.md) · [Governance](governance.md) · [Data Licensing (CC0)](data-license.md) · [Privacy Policy](privacy.md) · [ARM Upstream Provider Proposal](arm-upstream-proposal.md) · [ADR-0001](adr/0001-stage-libdvdread-disc-identity-migration.md) · [ADR-0002](adr/0002-post-quantum-cryptography-posture.md) · [ADR-0003](adr/0003-community-edit-voting.md) · [ADR-0004](adr/0004-federated-node-mode.md) |
