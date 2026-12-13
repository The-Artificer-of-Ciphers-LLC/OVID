import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import {
  buildBdCanonicalString,
  computeAacsFingerprint,
  computeBdFingerprint,
  fingerprintBluRay,
  fingerprintDisc,
  parseMpls,
  selectCanonicalPlaylists,
} from "../src/index.js";

function buildSyntheticMpls(opts: {
  version?: string;
  playItems: Array<{ clipId: string; inTicks: number; outTicks: number }>;
  audio?: Array<{ codingType: number; layout: number; lang: string }>;
  subtitles?: Array<{ codingType: number; lang: string }>;
  chapters?: number[];
}): Buffer {
  const headerSize = 40;
  const audio = opts.audio ?? [];
  const subs = opts.subtitles ?? [];

  // Build STN_table body
  const stnEntries: Buffer[] = [];
  for (const a of audio) {
    const entry = Buffer.from([3, 1, 0x11, 0x00]);
    const attr = Buffer.alloc(6, 0);
    attr[0] = 5;
    attr[1] = a.codingType;
    attr[2] = (a.layout & 0x0f) << 4;
    if (a.lang) attr.write(a.lang.slice(0, 3), 3, "ascii");
    stnEntries.push(entry, attr);
  }
  for (const s of subs) {
    const entry = Buffer.from([3, 1, 0x12, 0x00]);
    const attr =
      s.codingType === 0x90 ? Buffer.alloc(5, 0) : Buffer.alloc(6, 0);
    attr[0] = attr.length - 1;
    attr[1] = s.codingType;
    const langOff = s.codingType === 0x90 ? 2 : 3;
    if (s.lang) attr.write(s.lang.slice(0, 3), langOff, "ascii");
    stnEntries.push(entry, attr);
  }
  const stnBodyHeader = Buffer.alloc(14, 0);
  stnBodyHeader[2] = 0; // n_video
  stnBodyHeader[3] = audio.length;
  stnBodyHeader[4] = subs.length;
  const stnBody = Buffer.concat([stnBodyHeader, ...stnEntries]);

  // Build PlayItems
  const itemBuffers: Buffer[] = [];
  opts.playItems.forEach((pi, idx) => {
    const includeStn = idx === 0 && (audio.length > 0 || subs.length > 0);
    const stnSection = includeStn
      ? Buffer.concat([
          Buffer.from([(stnBody.length >> 8) & 0xff, stnBody.length & 0xff]),
          stnBody,
        ])
      : Buffer.alloc(0);

    const itemPayloadLen = 32 + stnSection.length;
    const itemBuf = Buffer.alloc(2 + itemPayloadLen, 0);
    itemBuf.writeUInt16BE(itemPayloadLen, 0);
    itemBuf.write(pi.clipId.slice(0, 5), 2, "ascii");
    itemBuf.write("M2TS", 7, "ascii");
    itemBuf.writeUInt32BE(pi.inTicks, 2 + 12);
    itemBuf.writeUInt32BE(pi.outTicks, 2 + 16);
    if (includeStn) {
      stnSection.copy(itemBuf, 2 + 32);
    }
    itemBuffers.push(itemBuf);
  });

  const itemsBlob = Buffer.concat(itemBuffers);
  const playlistSectionLen = 6 + itemsBlob.length;
  const playlistSection = Buffer.alloc(4 + playlistSectionLen, 0);
  playlistSection.writeUInt32BE(playlistSectionLen, 0);
  playlistSection.writeUInt16BE(opts.playItems.length, 6);
  itemsBlob.copy(playlistSection, 10);

  const chapters = opts.chapters ?? [];
  const markStart = headerSize + playlistSection.length;
  const markSectionLen = 2 + chapters.length * 14;
  const markSection = Buffer.alloc(4 + markSectionLen, 0);
  markSection.writeUInt32BE(markSectionLen, 0);
  markSection.writeUInt16BE(chapters.length, 4);
  chapters.forEach((ts, idx) => {
    const off = 6 + idx * 14;
    markSection[off + 1] = 1; // entry mark (chapter)
    markSection.writeUInt16BE(0, off + 2);
    markSection.writeUInt32BE(ts, off + 4);
  });

  const header = Buffer.alloc(headerSize, 0);
  header.write("MPLS", 0, "ascii");
  header.write(opts.version ?? "0200", 4, "ascii");
  header.writeUInt32BE(headerSize, 8);
  header.writeUInt32BE(markStart, 12);

  return Buffer.concat([header, playlistSection, markSection]);
}

describe("Blu-ray / UHD MPLS parser and OVID-BD-2 fingerprinter", () => {
  it("parses MPLS header, PlayItems, STN_table streams, and chapter marks", () => {
    const buf = buildSyntheticMpls({
      version: "0300",
      playItems: [
        { clipId: "00001", inTicks: 0, outTicks: 45_000 * 120 },
      ],
      audio: [{ codingType: 0x86, layout: 0x06, lang: "eng" }],
      subtitles: [
        { codingType: 0x90, lang: "eng" },
        { codingType: 0x90, lang: "" },
      ],
      chapters: [0, 45_000 * 60],
    });

    const pl = parseMpls(buf);
    assert.equal(pl.header.version, "0300");
    assert.equal(pl.playItems.length, 1);
    assert.equal(pl.playItems[0].clipId, "00001");
    assert.equal(pl.playItems[0].durationSeconds, 120);
    assert.deepEqual(pl.audioStreams, [
      { streamType: "DTS-HD MA", codec: "DTS-HD MA", language: "eng", channels: 6 },
    ]);
    assert.deepEqual(pl.subtitleStreams, [
      { streamType: "PGS", codec: "PGS", language: "eng", channels: 0 },
      { streamType: "PGS", codec: "PGS", language: "", channels: 0 },
    ]);
    assert.equal(pl.chapterMarks.length, 2);
  });

  it("filters short/loop-padded decoys, deduplicates clip sequences, and sorts by (-duration, clipSequence)", () => {
    const shortPl = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00010", inTicks: 0, outTicks: 45_000 * 30 }],
      }),
    );
    const loopDecoy = parseMpls(
      buildSyntheticMpls({
        playItems: [
          { clipId: "00020", inTicks: 0, outTicks: 45_000 * 30 },
          { clipId: "00020", inTicks: 0, outTicks: 45_000 * 30 },
          { clipId: "00020", inTicks: 0, outTicks: 45_000 * 30 },
        ],
      }),
    );
    const mainA = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00002", inTicks: 0, outTicks: 45_000 * 100 }],
      }),
    );
    const mainB = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00001", inTicks: 0, outTicks: 45_000 * 100 }],
      }),
    );
    const mainBDup = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00001", inTicks: 0, outTicks: 45_000 * 100 }],
      }),
    );

    const survivors = selectCanonicalPlaylists([
      ["00099.mpls", shortPl],
      ["00088.mpls", loopDecoy],
      ["00001.mpls", mainA],
      ["00002.mpls", mainB],
      ["00003.mpls", mainBDup],
    ]);

    assert.equal(survivors.length, 2);
    // Same duration (100s), so tie-break by clipId ascending: 00001 before 00002
    assert.equal(survivors[0].filename, "00002.mpls");
    assert.equal(survivors[1].filename, "00001.mpls");
  });

  it("encodes explicit audio/subtitle counts in OVID-BD-2 canonical string", () => {
    const plWithEmptySub = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00001", inTicks: 0, outTicks: 45_000 * 90 }],
        audio: [{ codingType: 0x81, layout: 0x03, lang: "eng" }],
        subtitles: [{ codingType: 0x90, lang: "" }],
        chapters: [0],
      }),
    );
    const plWithZeroSubs = parseMpls(
      buildSyntheticMpls({
        playItems: [{ clipId: "00001", inTicks: 0, outTicks: 45_000 * 90 }],
        audio: [{ codingType: 0x81, layout: 0x03, lang: "eng" }],
        subtitles: [],
        chapters: [0],
      }),
    );

    const c1 = buildBdCanonicalString([["00001.mpls", plWithEmptySub]]);
    const c2 = buildBdCanonicalString([["00001.mpls", plWithZeroSubs]]);
    assert.equal(c1, "OVID-BD-2|1|1:90:1:1:AC3+eng+2:1:");
    assert.equal(c2, "OVID-BD-2|1|1:90:1:1:AC3+eng+2:0:");
    assert.notEqual(c1, c2);

    assert.match(computeBdFingerprint(c1, false), /^bd2-[0-9a-f]{40}$/);
    assert.match(computeBdFingerprint(c1, true), /^uhd2-[0-9a-f]{40}$/);
  });

  it("computes AACS Tier 1 fingerprint and fingerprints a BDMV folder with UHD + AACS", async () => {
    const tmp = await mkdtemp(path.join(os.tmpdir(), "ovid-bd-test-"));
    try {
      const playlistDir = path.join(tmp, "bdmv", "playlist");
      const aacsDir = path.join(tmp, "aacs");
      await mkdir(playlistDir, { recursive: true });
      await mkdir(aacsDir, { recursive: true });

      const mplsBytes = buildSyntheticMpls({
        version: "0300",
        playItems: [{ clipId: "00001", inTicks: 0, outTicks: 45_000 * 120 }],
        audio: [{ codingType: 0x83, layout: 0x0c, lang: "eng" }],
        chapters: [0, 45_000 * 60],
      });
      await writeFile(path.join(playlistDir, "00000.mpls"), mplsBytes);

      const unitKeyBytes = Buffer.from("synthetic-unit-key-ro-inf-bytes");
      await writeFile(path.join(aacsDir, "unit_key_ro.inf"), unitKeyBytes);

      const res = await fingerprintDisc(tmp);
      assert.equal(res.format, "UHD");
      if (res.format !== "UHD") throw new Error("Expected UHD");

      const expectedAacs = computeAacsFingerprint(unitKeyBytes, true);
      assert.match(expectedAacs, /^uhd1-aacs-[0-9a-f]{40}$/);
      assert.equal(res.aacsFingerprint, expectedAacs);
      assert.deepEqual(res.fingerprintAliases, [expectedAacs]);
      assert.match(res.fingerprint, /^uhd2-[0-9a-f]{40}$/);
      assert.equal(res.playlists.length, 1);

      const direct = await fingerprintBluRay(path.join(tmp, "bdmv"));
      assert.equal(direct.fingerprint, res.fingerprint);
    } finally {
      await rm(tmp, { recursive: true, force: true });
    }
  });
});
