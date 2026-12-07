# OVID v0.3.0 Public Launch Announcements (`LAUNCH-02`)

## 1. GitHub Release / Discussion & r/DataHoarder / Doom9

**Title:** Introducing OVID v0.3.0 — Open Video Disc Identification Database (CC0, DVD/Blu-ray/4K UHD)

OVID is an open-source, community-driven database that uniquely identifies physical **DVD, Blu-ray, and 4K UHD** discs by their structural layout (not fragile volume labels) and returns normalized title, chapter, audio, and subtitle metadata. Think **MusicBrainz for video discs**.

- **Web UI:** https://oviddb.org
- **Client CLI:** `pip install ovid-client` (`ovid scan /dev/sr0`, `--wizard`, `--batch`)
- **CC0 Public Domain Data & Weekly Snapshots:** https://snapshots.oviddb.org
- **Self-Hosted Mirror:** `docker compose --profile mirror up`
- **Source (AGPL-3.0):** https://github.com/The-Artificer-of-Ciphers-LLC/OVID

**Why OVID?**
- Deterministic structural fingerprints (`dvdread1-*` + `dvd1-*` for DVD; `bd2-*`/`uhd2-*` + AACS Disc ID alias for Blu-ray/UHD)
- Two-contributor verification before public structural layout is trusted
- Built-in integration for **ARM (Automatic Ripping Machine)** with 5s non-blocking fallback

Help us grow the catalog! Install `ovid-client` and run `ovid scan` on your collection.

---

## 2. Automatic Ripping Machine (ARM) Community Post

**Title:** OVID v0.3.0 — Structural Disc Identification Integration for ARM

We've built an open CC0 disc identification database ([oviddb.org](https://oviddb.org)) with a drop-in ARM integration (`arm/identify_ovid.py` + `docker-compose.arm.yml`) that identifies DVDs, Blu-rays, and 4K UHDs by structure before falling back to TMDB/OMDb, and automatically registers unknown fingerprints.

Feedback and disc contributions via `ovid scan` or ARM auto-register are welcome!
