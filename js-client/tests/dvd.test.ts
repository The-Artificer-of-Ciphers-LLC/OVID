import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import {
  buildDvdCanonicalString,
  computeDvdFingerprint,
  decodeBcdTime,
  fingerprintDisc,
  fingerprintDvd,
  parseVmgIfo,
  parseVtsIfo,
} from "../src/index.js";

function buildSyntheticVmg(opts: {
  vtsCount?: number;
  titleCount?: number;
  discSide?: number;
  ttSrptSector?: number;
}): Buffer {
  const sector = opts.ttSrptSector ?? 1;
  const buf = Buffer.alloc(sector * 2048 + 16, 0);
  buf.write("DVDVIDEO-VMG", 0, "ascii");
  buf[0x002a] = opts.discSide ?? 0;
  buf.writeUInt16BE(opts.vtsCount ?? 1, 0x3e);
  buf.writeUInt32BE(sector, 0x00c4);
  buf.writeUInt16BE(opts.titleCount ?? 1, sector * 2048);
  return buf;
}

function buildSyntheticVts(opts: {
  aspectRatio?: "4:3" | "16:9" | null;
  audio?: Array<{ codingMode: number; channels: number; lang: string }>;
  subtitles?: Array<{ lang: string }>;
  pgcs?: Array<{
    hoursBcd: number;
    minsBcd: number;
    secsBcd: number;
    chapters: number;
  }>;
}): Buffer {
  const pgciOffset = 2048;
  const pgcs = opts.pgcs ?? [];
  const pgcStartRel = 8 + pgcs.length * 8;
  const pgcStride = 0x10;
  const totalSize = pgciOffset + pgcStartRel + pgcs.length * pgcStride + 32;
  const buf = Buffer.alloc(totalSize, 0);

  buf.write("DVDVIDEO-VTS", 0, "ascii");

  if (opts.aspectRatio === "4:3") {
    buf.writeUInt16BE(0x4000, 0x0200);
  } else if (opts.aspectRatio === "16:9") {
    buf.writeUInt16BE(0x4c00, 0x0200);
  }

  const audio = opts.audio ?? [];
  buf.writeUInt16BE(audio.length, 0x0202);
  audio.forEach((a, idx) => {
    const off = 0x0204 + idx * 8;
    buf[off] = (a.codingMode & 0x07) << 5;
    buf[off + 1] = (a.channels - 1) & 0x07;
    if (a.lang.length === 2) {
      buf.write(a.lang, off + 2, "ascii");
    }
  });

  const subs = opts.subtitles ?? [];
  buf.writeUInt16BE(subs.length, 0x0254);
  subs.forEach((s, idx) => {
    const off = 0x0256 + idx * 6;
    if (s.lang.length === 2) {
      buf.write(s.lang, off + 2, "ascii");
    }
  });

  buf.writeUInt32BE(1, 0x00cc);
  buf.writeUInt16BE(pgcs.length, pgciOffset);
  pgcs.forEach((p, idx) => {
    const ptrOff = pgciOffset + 8 + idx * 8;
    const relOff = pgcStartRel + idx * pgcStride;
    buf.writeUInt32BE(relOff, ptrOff + 4);

    const absOff = pgciOffset + relOff;
    buf[absOff + 0x02] = p.chapters;
    buf[absOff + 0x04] = p.hoursBcd;
    buf[absOff + 0x05] = p.minsBcd;
    buf[absOff + 0x06] = p.secsBcd;
    buf[absOff + 0x07] = 0xc0;
  });

  return buf;
}

describe("DVD parser and OVID-DVD-1 fingerprinter", () => {
  it("clamps invalid BCD nibbles (>= 10) to 0", () => {
    // 0xFA -> hi=15(>9->0), lo=10(>9->0) => 0h
    // 0x1F -> hi=1, lo=15(>9->0) => 10m
    // 0x59 -> 59s
    const secs = decodeBcdTime(Buffer.from([0xfa, 0x1f, 0x59, 0x00]));
    assert.equal(secs, 10 * 60 + 59);
  });

  it("parses VMG IFO metadata including discSide, vtsCount, and titleCount", () => {
    const vmgBuf = buildSyntheticVmg({
      vtsCount: 3,
      titleCount: 8,
      discSide: 1,
    });
    const vmg = parseVmgIfo(vmgBuf);
    assert.deepEqual(vmg, { vtsCount: 3, titleCount: 8, discSide: 1 });
  });

  it("throws on invalid VMG identifier or short buffer", () => {
    assert.throws(() => parseVmgIfo(Buffer.alloc(100)), /too short/);
    const bad = Buffer.alloc(300, 0);
    bad.write("NOT-A-VMG!!!", 0, "ascii");
    assert.throws(() => parseVmgIfo(bad), /Invalid VMG identifier/);
  });

  it("parses VTS IFO streams, aspect ratio, and PGCs", () => {
    const vtsBuf = buildSyntheticVts({
      aspectRatio: "16:9",
      audio: [
        { codingMode: 0, channels: 6, lang: "en" },
        { codingMode: 6, channels: 6, lang: "fr" },
      ],
      subtitles: [{ lang: "en" }, { lang: "es" }],
      pgcs: [{ hoursBcd: 0x01, minsBcd: 0x30, secsBcd: 0x45, chapters: 12 }],
    });
    const vts = parseVtsIfo(vtsBuf);
    assert.equal(vts.aspectRatio, "16:9");
    assert.deepEqual(vts.audioStreams, [
      { codec: "AC3", language: "en", channels: 6 },
      { codec: "DTS", language: "fr", channels: 6 },
    ]);
    assert.deepEqual(vts.subtitleStreams, [
      { language: "en" },
      { language: "es" },
    ]);
    assert.equal(vts.pgcList.length, 1);
    assert.equal(vts.pgcList[0].durationSeconds, 5445);
    assert.equal(vts.pgcList[0].chapterCount, 12);
  });

  it("builds OVID-DVD-1 canonical string and SHA-256 fingerprint", () => {
    const vmg = { vtsCount: 2, titleCount: 3, discSide: 1 };
    const vts1 = {
      pgcList: [
        { durationSeconds: 5400, chapterCount: 20, chapterStartTimes: [] },
      ],
      audioStreams: [{ codec: "AC3", language: "en", channels: 6 }],
      subtitleStreams: [{ language: "en" }, { language: "es" }],
      aspectRatio: "16:9" as const,
    };
    const vts2 = {
      pgcList: [],
      audioStreams: [],
      subtitleStreams: [],
      aspectRatio: null,
    };

    const canonical = buildDvdCanonicalString(vmg, [vts1, vts2]);
    assert.equal(canonical, "OVID-DVD-1|2|3|1:5400:20:en:en,es|0");

    const fp = computeDvdFingerprint(canonical);
    assert.match(fp, /^dvd1-[0-9a-f]{40}$/);
  });

  it("fingerprints a VIDEO_TS folder with case-insensitive lookup and AUDIO_TS detection", async () => {
    const tmp = await mkdtemp(path.join(os.tmpdir(), "ovid-dvd-test-"));
    try {
      const videoTs = path.join(tmp, "video_ts");
      const audioTs = path.join(tmp, "audio_ts");
      await mkdir(videoTs);
      await mkdir(audioTs);
      await writeFile(path.join(audioTs, "AUDIO_TS.IFO"), Buffer.alloc(16));

      await writeFile(
        path.join(videoTs, "video_ts.ifo"),
        buildSyntheticVmg({ vtsCount: 1, titleCount: 1, discSide: 2 }),
      );
      await writeFile(
        path.join(videoTs, "vts_01_0.ifo"),
        buildSyntheticVts({
          aspectRatio: "4:3",
          audio: [{ codingMode: 0, channels: 2, lang: "en" }],
          subtitles: [{ lang: "en" }],
          pgcs: [{ hoursBcd: 0x00, minsBcd: 0x45, secsBcd: 0x00, chapters: 8 }],
        }),
      );

      const res = await fingerprintDisc(tmp);
      assert.equal(res.format, "DVD");
      if (res.format !== "DVD") throw new Error("Expected DVD");
      assert.equal(res.discSide, 2);
      assert.equal(res.aspectRatio, "4:3");
      assert.equal(res.isHybridDvdAudio, true);
      assert.equal(res.canonicalString, "OVID-DVD-1|1|1|1:2700:8:en:en");
      assert.equal(res.fingerprint, computeDvdFingerprint(res.canonicalString));

      const direct = await fingerprintDvd(videoTs);
      assert.equal(direct.fingerprint, res.fingerprint);
    } finally {
      await rm(tmp, { recursive: true, force: true });
    }
  });
});
