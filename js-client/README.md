# @oviddb/client

Zero-dependency TypeScript / Node.js 20+ SDK for [OVID (Open Video Disc Identification Database)](https://oviddb.org).

Includes:
- **DVD (`OVID-DVD-1`)** IFO binary parser (`VIDEO_TS.IFO`, `VTS_XX_0.IFO`) and structural fingerprinter (`dvd1-*`).
- **Blu-ray / UHD (`OVID-BD-2` + AACS Tier 1)** MPLS binary parser, anti-obfuscation playlist selector, structural fingerprinter (`bd2-*` / `uhd2-*`), and AACS `Unit_Key_RO.inf` Disc ID (`bd1-aacs-*` / `uhd1-aacs-*`).
- **Auto-detect** (`fingerprintDisc`) for `BDMV` and `VIDEO_TS` folder trees.
- **Episode formatting** (`formatEpisodeCode`) for `S01E01` and multi-part `S01E01-E02`.
- **Typed REST client** (`OvidClient`, `OvidApiError`) using built-in `fetch` for all `/v1/*` and `/health` endpoints.

## Installation

```bash
npm install @oviddb/client
```

## Quick Start

```ts
import { fingerprintDisc, OvidClient, formatEpisodeCode } from "@oviddb/client";

const disc = await fingerprintDisc("/path/to/disc");
console.log(disc.fingerprint, disc.format);

const client = new OvidClient({
  baseUrl: "https://api.oviddb.org",
  token: process.env.OVID_TOKEN,
});

const lookup = await client.lookupDisc(disc.fingerprint);
if (lookup) {
  console.log(lookup.release?.title);
}

console.log(formatEpisodeCode(1, 1)); // "S01E01"
console.log(formatEpisodeCode(1, 1, 2)); // "S01E01-E02"
```

## License

AGPL-3.0-or-later
