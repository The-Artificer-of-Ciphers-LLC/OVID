/**
 * @oviddb/client — TypeScript / Node.js 20+ SDK for OVID.
 */

import { readdir, stat } from "node:fs/promises";
import path from "node:path";
import {
  buildBdCanonicalString,
  buildBdCanonicalStringFromSurvivors,
  computeAacsFingerprint,
  computeBdFingerprint,
  fingerprintBluRay,
  MAX_CLIP_REPEATS,
  MIN_DURATION_SECONDS,
  OVID_BD2_VERSION,
  parseMpls,
  selectCanonicalPlaylists,
} from "./bd.js";
import { OvidApiError, OvidClient } from "./client.js";
import {
  buildDvdCanonicalString,
  computeDvdFingerprint,
  decodeBcdTime,
  fingerprintDvd,
  mainFeatureAspectRatio,
  parseVmgIfo,
  parseVtsIfo,
} from "./dvd.js";
import type { DiscFingerprintResult } from "./types.js";

export * from "./types.js";
export {
  parseVmgIfo,
  parseVtsIfo,
  decodeBcdTime,
  mainFeatureAspectRatio,
  buildDvdCanonicalString,
  computeDvdFingerprint,
  fingerprintDvd,
  parseMpls,
  selectCanonicalPlaylists,
  buildBdCanonicalString,
  buildBdCanonicalStringFromSurvivors,
  computeBdFingerprint,
  computeAacsFingerprint,
  fingerprintBluRay,
  MIN_DURATION_SECONDS,
  MAX_CLIP_REPEATS,
  OVID_BD2_VERSION,
  OvidClient,
  OvidApiError,
};

/**
 * Format a TV episode code as `S01E01` or multi-part `S01E01-E02`.
 */
export function formatEpisodeCode(
  seasonNumber: number,
  episodeNumber: number,
  episodeEndNumber?: number | null,
): string {
  const s = String(seasonNumber).padStart(2, "0");
  const e = String(episodeNumber).padStart(2, "0");
  if (episodeEndNumber !== undefined && episodeEndNumber !== null) {
    const eEnd = String(episodeEndNumber).padStart(2, "0");
    return `S${s}E${e}-E${eEnd}`;
  }
  return `S${s}E${e}`;
}

/**
 * Auto-detect disc type (`BDMV` vs `VIDEO_TS`, case-insensitively) and
 * compute its OVID fingerprint.
 */
export async function fingerprintDisc(
  discPath: string,
): Promise<DiscFingerprintResult> {
  const resolved = path.resolve(discPath);
  const info = await stat(resolved).catch(() => null);
  if (!info || !info.isDirectory()) {
    throw new Error(`Path does not exist or is not a directory: ${resolved}`);
  }

  const baseUpper = path.basename(resolved).toUpperCase();
  if (baseUpper === "BDMV") {
    return fingerprintBluRay(resolved);
  }
  if (baseUpper === "VIDEO_TS") {
    return fingerprintDvd(resolved);
  }

  const entries = await readdir(resolved, { withFileTypes: true });
  const hasBdmv = entries.some(
    (e) => e.isDirectory() && e.name.toUpperCase() === "BDMV",
  );
  if (hasBdmv) {
    return fingerprintBluRay(resolved);
  }

  const hasVideoTs = entries.some(
    (e) => e.isDirectory() && e.name.toUpperCase() === "VIDEO_TS",
  );
  if (hasVideoTs) {
    return fingerprintDvd(resolved);
  }

  throw new Error(
    `No BDMV or VIDEO_TS directory found in ${resolved}`,
  );
}
