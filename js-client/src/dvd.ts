/**
 * Pure TypeScript IFO binary parser and OVID-DVD-1 fingerprinter.
 *
 * Matches Python `ovid.ifo_parser`, `ovid.fingerprint`, and `ovid.disc`
 * bit-for-bit.
 */

import { createHash } from "node:crypto";
import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import type {
  DvdAudioStream,
  DvdFingerprintResult,
  DvdSubtitleStream,
  PgcInfo,
  VmgInfo,
  VtsInfo,
} from "./types.js";

const SECTOR_SIZE = 2048;
const VMG_ID = "DVDVIDEO-VMG";
const VTS_ID = "DVDVIDEO-VTS";

const AUDIO_CODEC_MAP: Record<number, string> = {
  0: "AC3",
  2: "MPEG-1",
  3: "MPEG-2",
  4: "LPCM",
  6: "DTS",
};

function toBuffer(buf: Uint8Array | Buffer): Buffer {
  return Buffer.isBuffer(buf)
    ? buf
    : Buffer.from(buf.buffer, buf.byteOffset, buf.byteLength);
}

function decodeBcdByte(b: number): number {
  let hi = (b >> 4) & 0x0f;
  let lo = b & 0x0f;
  // Clamp invalid BCD nibbles (>= 10) to 0 to match Python ifo_parser.
  if (hi > 9) hi = 0;
  if (lo > 9) lo = 0;
  return hi * 10 + lo;
}

export function decodeBcdTime(buf: Uint8Array | Buffer, offset = 0): number {
  if (buf.length - offset < 4) {
    throw new Error(`BCD time requires 4 bytes, got ${buf.length - offset}`);
  }
  const hours = decodeBcdByte(buf[offset]);
  const minutes = decodeBcdByte(buf[offset + 1]);
  const seconds = decodeBcdByte(buf[offset + 2]);
  return hours * 3600 + minutes * 60 + seconds;
}

export function parseVmgIfo(input: Uint8Array | Buffer): VmgInfo {
  const data = toBuffer(input);
  if (data.length < 0x100) {
    throw new Error(
      `VMG data too short (${data.length} bytes); minimum ~256 bytes required`,
    );
  }

  const identifier = data.subarray(0, 12).toString("ascii");
  if (identifier !== VMG_ID) {
    throw new Error(
      `Invalid VMG identifier: expected '${VMG_ID}', got '${identifier}'`,
    );
  }

  const rawSide = data[0x002a];
  const discSide = rawSide === 1 || rawSide === 2 ? rawSide : null;
  const vtsCount = data.readUInt16BE(0x3e);

  const ttSrptSector = data.readUInt32BE(0x00c4);
  const ttSrptOffset = ttSrptSector * SECTOR_SIZE;

  if (ttSrptOffset + 2 > data.length) {
    return { vtsCount, titleCount: 0, discSide };
  }

  const titleCount = data.readUInt16BE(ttSrptOffset);
  return { vtsCount, titleCount, discSide };
}

function parseAudioStreams(data: Buffer): DvdAudioStream[] {
  if (data.length < 0x0204) {
    return [];
  }

  const streamCount = Math.min(data.readUInt16BE(0x0202), 8);
  if (streamCount === 0) {
    return [];
  }

  const streams: DvdAudioStream[] = [];
  const base = 0x0204;

  for (let i = 0; i < streamCount; i++) {
    const offset = base + i * 8;
    if (offset + 8 > data.length) {
      break;
    }

    const codingByte = data[offset];
    const codingMode = (codingByte >> 5) & 0x07;
    const codec = AUDIO_CODEC_MAP[codingMode] ?? `unknown(${codingMode})`;

    const langHi = data[offset + 2];
    const langLo = data[offset + 3];
    const language =
      0x20 < langHi && langHi < 0x7f && 0x20 < langLo && langLo < 0x7f
        ? String.fromCharCode(langHi, langLo)
        : "";

    const channels = (data[offset + 1] & 0x07) + 1;
    streams.push({ codec, language, channels });
  }

  return streams;
}

function parseSubtitleStreams(data: Buffer): DvdSubtitleStream[] {
  if (data.length < 0x0256) {
    return [];
  }

  const streamCount = Math.min(data.readUInt16BE(0x0254), 32);
  if (streamCount === 0) {
    return [];
  }

  const streams: DvdSubtitleStream[] = [];
  const base = 0x0256;

  for (let i = 0; i < streamCount; i++) {
    const offset = base + i * 6;
    if (offset + 6 > data.length) {
      break;
    }

    const langHi = data[offset + 2];
    const langLo = data[offset + 3];
    const language =
      0x20 < langHi && langHi < 0x7f && 0x20 < langLo && langLo < 0x7f
        ? String.fromCharCode(langHi, langLo)
        : "";

    streams.push({ language });
  }

  return streams;
}

function parseVideoAspectRatio(data: Buffer): "4:3" | "16:9" | null {
  if (data.length < 0x0202) {
    return null;
  }
  if (data.readUInt16BE(0x0200) === 0) {
    return null;
  }
  const dar = (data[0x0200] >> 2) & 0x03;
  if (dar === 0) return "4:3";
  if (dar === 3) return "16:9";
  return null;
}

function parsePgci(data: Buffer, pgciOffset: number): PgcInfo[] {
  if (pgciOffset + 8 > data.length) {
    return [];
  }

  const pgcCount = data.readUInt16BE(pgciOffset);
  if (pgcCount === 0) {
    return [];
  }

  const pgcs: PgcInfo[] = [];
  const searchPtrBase = pgciOffset + 8;

  for (let i = 0; i < pgcCount; i++) {
    const entryOffset = searchPtrBase + i * 8;
    if (entryOffset + 8 > data.length) {
      break;
    }

    const pgcRelOffset = data.readUInt32BE(entryOffset + 4);
    const pgcAbsOffset = pgciOffset + pgcRelOffset;

    if (pgcAbsOffset + 8 > data.length) {
      break;
    }

    const nrOfPrograms = data[pgcAbsOffset + 0x02];
    const chapterCount = nrOfPrograms;
    const durationSeconds = decodeBcdTime(data, pgcAbsOffset + 0x04);

    let chapterStartTimes: number[] = [];
    try {
      if (pgcAbsOffset + 0xea <= data.length && nrOfPrograms > 0) {
        const pgmMapRel = data.readUInt16BE(pgcAbsOffset + 0xe6);
        const cellPbRel = data.readUInt16BE(pgcAbsOffset + 0xe8);
        const pgmMapAbs = pgcAbsOffset + pgmMapRel;
        const cellPbAbs = pgcAbsOffset + cellPbRel;

        for (let p = 0; p < nrOfPrograms; p++) {
          if (pgmMapAbs + p + 1 > data.length) {
            break;
          }
          const cellIndex = data[pgmMapAbs + p];
          const cellEntryAbs = cellPbAbs + (cellIndex - 1) * 24;
          if (cellIndex < 1 || cellEntryAbs < 0 || cellEntryAbs + 4 > data.length) {
            break;
          }
          chapterStartTimes.push(decodeBcdTime(data, cellEntryAbs));
        }
      }
    } catch {
      chapterStartTimes = [];
    }

    pgcs.push({
      durationSeconds,
      chapterCount,
      chapterStartTimes,
    });
  }

  return pgcs;
}

export function parseVtsIfo(input: Uint8Array | Buffer): VtsInfo {
  const data = toBuffer(input);
  if (data.length < 0x100) {
    throw new Error(
      `VTS data too short (${data.length} bytes); minimum ~256 bytes required`,
    );
  }

  const identifier = data.subarray(0, 12).toString("ascii");
  if (identifier !== VTS_ID) {
    throw new Error(
      `Invalid VTS identifier: expected '${VTS_ID}', got '${identifier}'`,
    );
  }

  const aspectRatio = parseVideoAspectRatio(data);
  const audioStreams = parseAudioStreams(data);
  const subtitleStreams = parseSubtitleStreams(data);

  const pgciSector = data.readUInt32BE(0x00cc);
  const pgciOffset = pgciSector * SECTOR_SIZE;
  const pgcList = parsePgci(data, pgciOffset);

  return {
    pgcList,
    audioStreams,
    subtitleStreams,
    aspectRatio,
  };
}

export function mainFeatureAspectRatio(
  vtsList: VtsInfo[],
): "4:3" | "16:9" | null {
  let bestRatio: "4:3" | "16:9" | null = null;
  let bestDur = -1;

  for (const vts of vtsList) {
    if (vts.aspectRatio === null) {
      continue;
    }
    let vtsMax = 0;
    for (const p of vts.pgcList) {
      if (p.durationSeconds > vtsMax) {
        vtsMax = p.durationSeconds;
      }
    }
    if (vtsMax > bestDur) {
      bestDur = vtsMax;
      bestRatio = vts.aspectRatio;
    }
  }

  return bestRatio;
}

export function buildDvdCanonicalString(
  vmg: VmgInfo,
  vtsList: VtsInfo[],
): string {
  const parts: string[] = [
    "OVID-DVD-1",
    String(vmg.vtsCount),
    String(vmg.titleCount),
  ];

  for (const vts of vtsList) {
    const audioStr = vts.audioStreams.map((s) => s.language).join(",");
    const subsStr = vts.subtitleStreams.map((s) => s.language).join(",");

    const pgcEntries = vts.pgcList.map(
      (pgc) =>
        `${pgc.durationSeconds}:${pgc.chapterCount}:${audioStr}:${subsStr}`,
    );

    const pgcCount = vts.pgcList.length;
    if (pgcEntries.length > 0) {
      parts.push(`${pgcCount}:${pgcEntries.join(",")}`);
    } else {
      parts.push(String(pgcCount));
    }
  }

  return parts.join("|");
}

export function computeDvdFingerprint(canonical: string): string {
  const digest = createHash("sha256").update(canonical, "utf8").digest("hex");
  return `dvd1-${digest.slice(0, 40)}`;
}

async function findVideoTsDir(discPath: string): Promise<string> {
  const resolved = path.resolve(discPath);
  const info = await stat(resolved).catch(() => null);
  if (!info || !info.isDirectory()) {
    throw new Error(`Path does not exist or is not a directory: ${resolved}`);
  }

  if (path.basename(resolved).toUpperCase() === "VIDEO_TS") {
    return resolved;
  }

  const entries = await readdir(resolved, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name.toUpperCase() === "VIDEO_TS" && entry.isDirectory()) {
      return path.join(resolved, path.basename(entry.name));
    }
  }

  throw new Error(`No VIDEO_TS directory found in ${resolved}`);
}

async function readIfoCaseInsensitive(
  videoTsDir: string,
  targetName: string,
): Promise<Buffer> {
  const upper = targetName.toUpperCase();
  const entries = await readdir(videoTsDir, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name.toUpperCase() === upper && entry.isFile()) {
      return readFile(path.join(videoTsDir, path.basename(entry.name)));
    }
  }
  throw new Error(`IFO file not found: ${targetName} in ${videoTsDir}`);
}

async function hasAudioTs(videoTsDir: string): Promise<boolean> {
  const parent = path.dirname(videoTsDir);
  const entries = await readdir(parent, { withFileTypes: true }).catch(
    () => [],
  );
  for (const entry of entries) {
    if (entry.name.toUpperCase() === "AUDIO_TS" && entry.isDirectory()) {
      const audioDir = path.join(parent, path.basename(entry.name));
      const audioFiles = await readdir(audioDir, { withFileTypes: true }).catch(
        () => [],
      );
      return audioFiles.some((f) => f.isFile());
    }
  }
  return false;
}

export async function fingerprintDvd(
  discPath: string,
): Promise<DvdFingerprintResult> {
  const videoTsDir = await findVideoTsDir(discPath);
  const entries = await readdir(videoTsDir, { withFileTypes: true });
  const ifoFiles = entries.filter(
    (e) => e.isFile() && e.name.toUpperCase().endsWith(".IFO"),
  );
  if (ifoFiles.length === 0) {
    throw new Error(`No IFO files found in VIDEO_TS at: ${discPath}`);
  }

  const vmgData = await readIfoCaseInsensitive(videoTsDir, "VIDEO_TS.IFO");
  const vmg = parseVmgIfo(vmgData);

  const vtsList: VtsInfo[] = [];
  for (let i = 1; i <= vmg.vtsCount; i++) {
    const vtsName = `VTS_${String(i).padStart(2, "0")}_0.IFO`;
    const vtsData = await readIfoCaseInsensitive(videoTsDir, vtsName);
    vtsList.push(parseVtsIfo(vtsData));
  }

  const canonicalString = buildDvdCanonicalString(vmg, vtsList);
  const fingerprint = computeDvdFingerprint(canonicalString);
  const aspectRatio = mainFeatureAspectRatio(vtsList);
  const isHybridDvdAudio = await hasAudioTs(videoTsDir);

  return {
    fingerprint,
    canonicalString,
    format: "DVD",
    discSide: vmg.discSide,
    aspectRatio,
    isHybridDvdAudio,
    vmg,
    vtsList,
  };
}
