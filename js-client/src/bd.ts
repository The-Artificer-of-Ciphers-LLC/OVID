/**
 * Pure TypeScript MPLS binary parser, OVID-BD-2 fingerprinter, and AACS Tier 1
 * Disc ID calculator.
 *
 * Matches Python `ovid.mpls_parser`, `ovid.bd2_spec`, `ovid.bd_fingerprint`,
 * `ovid.disc_identity`, and `ovid.bd_disc` bit-for-bit.
 */

import { createHash } from "node:crypto";
import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import type {
  BdFingerprintResult,
  BdStreamEntry,
  ChapterMark,
  MplsHeader,
  MplsPlaylist,
  PlayItem,
  SelectedPlaylist,
} from "./types.js";

export const OVID_BD2_VERSION = "OVID-BD-2";
export const MIN_DURATION_SECONDS = 60.0;
export const MAX_CLIP_REPEATS = 2;

const MPLS_MAGIC = "MPLS";
const TICK_RATE = 45_000;

const STREAM_CODING_TYPE_MAP: Record<number, string> = {
  0x01: "MPEG-2 Video",
  0x02: "MPEG-2 Video",
  0x1b: "H.264/AVC",
  0x24: "H.265/HEVC",
  0x80: "LPCM",
  0x81: "AC3",
  0x82: "DTS",
  0x83: "TrueHD",
  0x84: "AC3+",
  0x85: "DTS-HD HR",
  0x86: "DTS-HD MA",
  0xa1: "AC3+ Secondary",
  0xa2: "DTS-HD Secondary",
  0x90: "PGS",
  0x91: "IG",
  0x92: "Text Subtitle",
};

const AUDIO_CODING_TYPES = new Set([
  0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0xa1, 0xa2,
]);

const CHANNEL_MAP: Record<number, number> = {
  0x01: 1,
  0x03: 2,
  0x06: 6,
  0x0c: 8,
};

function toBuffer(buf: Uint8Array | Buffer): Buffer {
  return Buffer.isBuffer(buf)
    ? buf
    : Buffer.from(buf.buffer, buf.byteOffset, buf.byteLength);
}

function ticksToSeconds(ticks: number): number {
  return Math.round((ticks / TICK_RATE) * 1000) / 1000;
}

function decodeAsciiStripNull(
  data: Buffer,
  start: number,
  end: number,
  attrEnd: number,
): string {
  if (end > attrEnd) {
    return "";
  }
  const slice = data.subarray(start, end);
  for (let i = 0; i < slice.length; i++) {
    if (slice[i] >= 0x80) {
      return "";
    }
  }
  // Strip leading/trailing null bytes (\x00) to match Python .strip("\x00")
  let str = slice.toString("ascii");
  let s = 0;
  let e = str.length;
  while (s < e && str.charCodeAt(s) === 0) s++;
  while (e > s && str.charCodeAt(e - 1) === 0) e--;
  return str.slice(s, e);
}

function parseHeader(data: Buffer): MplsHeader {
  if (data.length < 40) {
    throw new Error(
      `MPLS data too short (${data.length} bytes); minimum 40 bytes required for header`,
    );
  }

  const magic = data.subarray(0, 4).toString("ascii");
  if (magic !== MPLS_MAGIC) {
    throw new Error(
      `Invalid MPLS magic: expected '${MPLS_MAGIC}', got '${magic}'`,
    );
  }

  const version = data.subarray(4, 8).toString("ascii");
  const playlistStart = data.readUInt32BE(8);
  const markStart = data.readUInt32BE(12);

  return { version, playlistStart, markStart };
}

function parseStnTable(
  data: Buffer,
  stnOffset: number,
  stnLength: number,
): { audioStreams: BdStreamEntry[]; subtitleStreams: BdStreamEntry[] } {
  const audioStreams: BdStreamEntry[] = [];
  const subtitleStreams: BdStreamEntry[] = [];

  if (stnOffset + 14 > data.length) {
    return { audioStreams, subtitleStreams };
  }

  const nVideo = data[stnOffset + 2];
  const nAudio = data[stnOffset + 3];
  const nPg = data[stnOffset + 4];
  const totalEntries = nVideo + nAudio + nPg;

  let pos = stnOffset + 14;
  const stnEnd = Math.min(data.length, stnOffset + stnLength);

  for (let i = 0; i < totalEntries; i++) {
    if (pos >= stnEnd) break;

    const entryLen = data[pos];
    pos = pos + 1 + entryLen;
    if (pos >= stnEnd) break;

    const attrLen = data[pos];
    const codingOffset = pos + 1;
    const attrEnd = codingOffset + attrLen;
    if (attrEnd > data.length) break;

    if (attrLen >= 1) {
      const codingType = data[codingOffset];
      const codecName =
        STREAM_CODING_TYPE_MAP[codingType] ??
        `unknown(0x${codingType.toString(16).toUpperCase().padStart(2, "0")})`;

      if (AUDIO_CODING_TYPES.has(codingType)) {
        let channels = 0;
        if (codingOffset + 2 <= attrEnd) {
          const formatByte = data[codingOffset + 1];
          const channelLayout = (formatByte >> 4) & 0x0f;
          channels = CHANNEL_MAP[channelLayout] ?? channelLayout;
        }
        const language = decodeAsciiStripNull(
          data,
          codingOffset + 2,
          codingOffset + 5,
          attrEnd,
        );
        audioStreams.push({
          streamType: codecName,
          codec: codecName,
          language,
          channels,
        });
      } else if (codingType === 0x90) {
        const language = decodeAsciiStripNull(
          data,
          codingOffset + 1,
          codingOffset + 4,
          attrEnd,
        );
        subtitleStreams.push({
          streamType: codecName,
          codec: codecName,
          language,
          channels: 0,
        });
      } else if (codingType === 0x92) {
        const language = decodeAsciiStripNull(
          data,
          codingOffset + 2,
          codingOffset + 5,
          attrEnd,
        );
        subtitleStreams.push({
          streamType: codecName,
          codec: codecName,
          language,
          channels: 0,
        });
      }
    }

    pos = attrEnd;
  }

  return { audioStreams, subtitleStreams };
}

function parsePlayItems(
  data: Buffer,
  playlistOffset: number,
): {
  playItems: PlayItem[];
  audioStreams: BdStreamEntry[];
  subtitleStreams: BdStreamEntry[];
} {
  const playItems: PlayItem[] = [];
  const allAudio: BdStreamEntry[] = [];
  const allSubs: BdStreamEntry[] = [];

  if (playlistOffset + 4 > data.length) {
    throw new Error(
      `MPLS truncated at offset 0x${playlistOffset.toString(16)}: missing PlayList section length`,
    );
  }
  const sectionLength = data.readUInt32BE(playlistOffset);
  const sectionEnd = playlistOffset + 4 + sectionLength;

  if (playlistOffset + 10 > data.length) {
    throw new Error(
      `MPLS truncated: PlayList header requires 10 bytes at offset 0x${playlistOffset.toString(16)}`,
    );
  }

  const nPlayItems = data.readUInt16BE(playlistOffset + 6);
  let pos = playlistOffset + 10;

  for (let i = 0; i < nPlayItems; i++) {
    if (pos + 2 > data.length || pos >= sectionEnd) break;

    const itemLength = data.readUInt16BE(pos);
    const itemStart = pos + 2;

    if (itemStart + 20 > data.length) break;

    const clipIdBytes = data.subarray(itemStart, itemStart + 5);
    let isAscii = true;
    for (let j = 0; j < clipIdBytes.length; j++) {
      if (clipIdBytes[j] >= 0x80) {
        isAscii = false;
        break;
      }
    }
    const clipId = isAscii
      ? clipIdBytes.toString("ascii")
      : clipIdBytes.toString("hex");

    const isMultiAngle = ((data[itemStart + 10] >> 4) & 0x01) !== 0;
    const inTime = data.readUInt32BE(itemStart + 12);
    const outTime = data.readUInt32BE(itemStart + 16);
    const durationSeconds =
      outTime >= inTime ? ticksToSeconds(outTime - inTime) : 0.0;

    playItems.push({
      clipId,
      inTime,
      outTime,
      durationSeconds,
    });

    let stnOffset = itemStart + 32;
    if (isMultiAngle && stnOffset + 2 <= data.length) {
      const numAngles = data[stnOffset];
      stnOffset += 2 + Math.max(0, numAngles - 1) * 10;
    }

    if (stnOffset + 2 <= data.length && stnOffset < itemStart + itemLength) {
      const stnLength = data.readUInt16BE(stnOffset);
      const stnDataOffset = stnOffset + 2;
      if (stnLength > 0 && stnDataOffset + stnLength <= data.length) {
        const { audioStreams, subtitleStreams } = parseStnTable(
          data,
          stnDataOffset,
          stnLength,
        );
        if (allAudio.length === 0 && audioStreams.length > 0) {
          allAudio.push(...audioStreams);
        }
        if (allSubs.length === 0 && subtitleStreams.length > 0) {
          allSubs.push(...subtitleStreams);
        }
      }
    }

    pos = itemStart + itemLength;
  }

  return { playItems, audioStreams: allAudio, subtitleStreams: allSubs };
}

function parseMarks(data: Buffer, markOffset: number): ChapterMark[] {
  const marks: ChapterMark[] = [];
  if (markOffset + 4 > data.length) {
    throw new Error(
      `MPLS truncated at offset 0x${markOffset.toString(16)}: missing PlayListMark section length`,
    );
  }

  // Read section length (matches Python _safe_unpack)
  data.readUInt32BE(markOffset);

  if (markOffset + 6 > data.length) {
    return marks;
  }

  const nMarks = data.readUInt16BE(markOffset + 4);
  let pos = markOffset + 6;

  for (let i = 0; i < nMarks; i++) {
    if (pos + 14 > data.length) break;

    const markType = data[pos + 1];
    const playItemRef = data.readUInt16BE(pos + 2);
    const timestamp = data.readUInt32BE(pos + 4);

    marks.push({
      markType,
      playItemRef,
      timestamp,
      durationSeconds: ticksToSeconds(timestamp),
    });

    pos += 14;
  }

  return marks;
}

export function parseMpls(input: Uint8Array | Buffer): MplsPlaylist {
  const data = toBuffer(input);
  if (data.length === 0) {
    throw new Error("MPLS data is empty (0 bytes)");
  }

  const header = parseHeader(data);
  const { playItems, audioStreams, subtitleStreams } = parsePlayItems(
    data,
    header.playlistStart,
  );

  let chapterMarks: ChapterMark[] = [];
  if (header.markStart > 0 && header.markStart < data.length) {
    chapterMarks = parseMarks(data, header.markStart);
  }

  return {
    header,
    playItems,
    audioStreams,
    subtitleStreams,
    chapterMarks,
  };
}

export type PlaylistInput =
  | Array<[string, MplsPlaylist]>
  | Array<{ filename: string; playlist: MplsPlaylist }>
  | MplsPlaylist[];

function normalizePlaylistInputs(
  playlists: PlaylistInput,
): Array<[string, MplsPlaylist]> {
  return playlists.map((item, idx) => {
    if (Array.isArray(item)) {
      return item;
    }
    if ("playlist" in item) {
      return [item.filename, item.playlist];
    }
    return [item.mplsName ?? `playlist_${idx}.mpls`, item];
  });
}

function totalDuration(pl: MplsPlaylist): number {
  let sum = 0;
  for (const pi of pl.playItems) {
    sum += pi.durationSeconds;
  }
  return sum;
}

function clipRepeatCount(pl: MplsPlaylist): number {
  if (pl.playItems.length === 0) return 0;
  const counts = new Map<string, number>();
  let maxCount = 0;
  for (const pi of pl.playItems) {
    const next = (counts.get(pi.clipId) ?? 0) + 1;
    counts.set(pi.clipId, next);
    if (next > maxCount) maxCount = next;
  }
  return maxCount;
}

function clipSequenceKey(pl: MplsPlaylist): string {
  return JSON.stringify(
    pl.playItems.map((pi) => [pi.clipId, pi.inTime, pi.outTime]),
  );
}

function compareClipSequences(a: MplsPlaylist, b: MplsPlaylist): number {
  const len = Math.min(a.playItems.length, b.playItems.length);
  for (let i = 0; i < len; i++) {
    const pa = a.playItems[i];
    const pb = b.playItems[i];
    if (pa.clipId !== pb.clipId) {
      return pa.clipId < pb.clipId ? -1 : 1;
    }
    if (pa.inTime !== pb.inTime) {
      return pa.inTime - pb.inTime;
    }
    if (pa.outTime !== pb.outTime) {
      return pa.outTime - pb.outTime;
    }
  }
  return a.playItems.length - b.playItems.length;
}

export function selectCanonicalPlaylists(
  playlists: PlaylistInput,
): SelectedPlaylist[] {
  const normalized = normalizePlaylistInputs(playlists);
  const filtered: SelectedPlaylist[] = [];

  for (const [filename, playlist] of normalized) {
    const dur = totalDuration(playlist);
    if (
      dur >= MIN_DURATION_SECONDS &&
      clipRepeatCount(playlist) <= MAX_CLIP_REPEATS
    ) {
      filtered.push({ filename, playlist, durationSeconds: dur });
    }
  }

  if (filtered.length === 0) {
    throw new Error(
      `No valid playlists after 60-second filter (had ${normalized.length} playlist(s), all under ${MIN_DURATION_SECONDS}s)`,
    );
  }

  // Dedup by content-based clip sequence — first occurrence wins.
  const deduped = new Map<string, SelectedPlaylist>();
  for (const entry of filtered) {
    const key = clipSequenceKey(entry.playlist);
    if (!deduped.has(key)) {
      deduped.set(key, entry);
    }
  }

  const survivors = Array.from(deduped.values());
  survivors.sort((a, b) => {
    if (a.durationSeconds !== b.durationSeconds) {
      return b.durationSeconds - a.durationSeconds;
    }
    return compareClipSequences(a.playlist, b.playlist);
  });

  return survivors;
}

export function buildBdCanonicalStringFromSurvivors(
  survivors: SelectedPlaylist[],
): string {
  const parts: string[] = [OVID_BD2_VERSION, String(survivors.length)];

  for (const { playlist: pl, durationSeconds: dur } of survivors) {
    const playItemCount = pl.playItems.length;
    const totalDur = Math.trunc(dur);
    let chapterCount = 0;
    for (const m of pl.chapterMarks) {
      if (m.markType === 1) chapterCount++;
    }

    const audioInfo = pl.audioStreams
      .map((s) => `${s.codec}+${s.language}+${s.channels}`)
      .join(",");
    const audioCount = pl.audioStreams.length;

    const subtitleInfo = pl.subtitleStreams.map((s) => s.language).join(",");
    const subtitleCount = pl.subtitleStreams.length;

    parts.push(
      `${playItemCount}:${totalDur}:${chapterCount}:${audioCount}:${audioInfo}:${subtitleCount}:${subtitleInfo}`,
    );
  }

  return parts.join("|");
}

export function buildBdCanonicalString(
  playlists: PlaylistInput,
  _isUhd = false,
): string {
  const survivors = selectCanonicalPlaylists(playlists);
  return buildBdCanonicalStringFromSurvivors(survivors);
}

export function computeBdFingerprint(
  canonical: string,
  isUhd: boolean,
): string {
  const digest = createHash("sha256").update(canonical, "utf8").digest("hex");
  const prefix = isUhd ? "uhd2-" : "bd2-";
  return `${prefix}${digest.slice(0, 40)}`;
}

export function computeAacsFingerprint(
  unitKeyBytes: Uint8Array | Buffer,
  isUhd: boolean,
): string {
  const sha1 = createHash("sha1").update(unitKeyBytes).digest("hex");
  const prefix = isUhd ? "uhd1-aacs-" : "bd1-aacs-";
  return `${prefix}${sha1}`;
}

async function findBdmvDir(
  discPath: string,
): Promise<{ rootDir: string; bdmvDir: string }> {
  const resolved = path.resolve(discPath);
  const info = await stat(resolved).catch(() => null);
  if (!info || !info.isDirectory()) {
    throw new Error(`Path is not a directory: ${resolved}`);
  }

  if (path.basename(resolved).toUpperCase() === "BDMV") {
    return { rootDir: path.dirname(resolved), bdmvDir: resolved };
  }

  const entries = await readdir(resolved, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name.toUpperCase() === "BDMV" && entry.isDirectory()) {
      return {
        rootDir: resolved,
        bdmvDir: path.join(resolved, path.basename(entry.name)),
      };
    }
  }

  throw new Error(`No BDMV directory found in ${resolved}`);
}

async function findSubdirCaseInsensitive(
  parentDir: string,
  targetName: string,
): Promise<string | null> {
  const upper = targetName.toUpperCase();
  const entries = await readdir(parentDir, { withFileTypes: true }).catch(
    () => [],
  );
  for (const entry of entries) {
    if (entry.name.toUpperCase() === upper && entry.isDirectory()) {
      return path.join(parentDir, path.basename(entry.name));
    }
  }
  return null;
}

async function readAacsUnitKey(rootDir: string): Promise<Buffer | null> {
  const aacsDir = await findSubdirCaseInsensitive(rootDir, "AACS");
  if (!aacsDir) return null;

  const entries = await readdir(aacsDir, { withFileTypes: true }).catch(
    () => [],
  );
  for (const entry of entries) {
    if (entry.name.toUpperCase() === "UNIT_KEY_RO.INF" && entry.isFile()) {
      const data = await readFile(path.join(aacsDir, path.basename(entry.name)));
      return data.length > 0 ? data : null;
    }
  }
  return null;
}

export async function fingerprintBluRay(
  discPath: string,
): Promise<BdFingerprintResult> {
  const { rootDir, bdmvDir } = await findBdmvDir(discPath);
  const playlistDir = await findSubdirCaseInsensitive(bdmvDir, "PLAYLIST");
  if (!playlistDir) {
    throw new Error(`No PLAYLIST directory found in BDMV at ${bdmvDir}`);
  }

  const dirEntries = await readdir(playlistDir, { withFileTypes: true });
  const mplsFiles = dirEntries
    .filter((e) => e.isFile() && e.name.toUpperCase().endsWith(".MPLS"))
    .map((e) => path.basename(e.name))
    .sort();

  if (mplsFiles.length === 0) {
    throw new Error("No MPLS playlist files found in BDMV/PLAYLIST");
  }

  const parsedPlaylists: Array<[string, MplsPlaylist]> = [];
  for (const fname of mplsFiles) {
    try {
      const data = await readFile(path.join(playlistDir, fname));
      const pl = parseMpls(data);
      parsedPlaylists.push([fname, { ...pl, mplsName: fname }]);
    } catch {
      // Skip malformed MPLS files matching Python bd_disc.py
      continue;
    }
  }

  if (parsedPlaylists.length === 0) {
    throw new Error(
      "All MPLS files in BDMV/PLAYLIST are malformed or unreadable",
    );
  }

  const isUhd = parsedPlaylists.some(([, pl]) => pl.header.version === "0300");
  const format: "BD" | "UHD" = isUhd ? "UHD" : "BD";

  const unitKeyData = await readAacsUnitKey(rootDir).catch(() => null);
  const aacsFingerprint = unitKeyData
    ? computeAacsFingerprint(unitKeyData, isUhd)
    : null;

  let survivors: SelectedPlaylist[] | null = null;
  let selectionError: unknown = null;
  try {
    survivors = selectCanonicalPlaylists(parsedPlaylists);
  } catch (err) {
    selectionError = err;
  }

  if (survivors !== null) {
    const canonicalString = buildBdCanonicalStringFromSurvivors(survivors);
    const fingerprint = computeBdFingerprint(canonicalString, isUhd);
    const fingerprintAliases = aacsFingerprint ? [aacsFingerprint] : [];
    const playlists = survivors.map((s) => s.playlist);
    return {
      fingerprint,
      canonicalString,
      format,
      aacsFingerprint,
      fingerprintAliases,
      playlists,
    };
  }

  if (aacsFingerprint !== null) {
    return {
      fingerprint: aacsFingerprint,
      canonicalString: "",
      format,
      aacsFingerprint,
      fingerprintAliases: [],
      playlists: [],
    };
  }

  throw selectionError instanceof Error
    ? selectionError
    : new Error("No valid playlists found");
}
