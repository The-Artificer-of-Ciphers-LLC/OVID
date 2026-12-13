import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatEpisodeCode, OvidApiError, OvidClient } from "../src/index.js";

interface CapturedRequest {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

function createMockFetch(
  status: number,
  responseBody: unknown,
  headers?: Record<string, string>,
): { fetch: typeof globalThis.fetch; calls: CapturedRequest[] } {
  const calls: CapturedRequest[] = [];
  const mockFetch: typeof globalThis.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = init?.method ?? "GET";
    const reqHeaders = (init?.headers ?? {}) as Record<string, string>;
    const body =
      typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ url, method, headers: reqHeaders, body });

    const text =
      responseBody === undefined ? "" : JSON.stringify(responseBody);
    return new Response(text, {
      status,
      headers: { "Content-Type": "application/json", ...(headers ?? {}) },
    });
  };
  return { fetch: mockFetch, calls };
}

describe("formatEpisodeCode", () => {
  it("formats single and multi-part episode codes", () => {
    assert.equal(formatEpisodeCode(1, 1), "S01E01");
    assert.equal(formatEpisodeCode(1, 1, 2), "S01E01-E02");
    assert.equal(formatEpisodeCode(0, 5), "S00E05");
    assert.equal(formatEpisodeCode(12, 10, null), "S12E10");
  });
});

describe("OvidClient", () => {
  it("covers all 23 REST endpoints with expected methods, paths, and auth headers", async () => {
    const { fetch, calls } = createMockFetch(200, { ok: true });
    const client = new OvidClient({
      baseUrl: "https://api.example.org/",
      token: "test-jwt",
      fetch,
    });

    await client.health();
    await client.whoami();
    await client.lookupDisc("dvd1-abc");
    await client.lookupUpc("012345678905");
    await client.search("Matrix", { type: "movie", year: 1999, page: 2 });
    await client.submitDisc({
      fingerprint: "dvd1-abc",
      format: "DVD",
      release: { title: "The Matrix", content_type: "movie", year: 1999 },
    });
    await client.registerDisc({
      fingerprint: "dvd1-abc",
      format: "DVD",
      disc_label: "MATRIX",
    });
    await client.patchDisc("dvd1-abc", { edition_name: "Special" });
    await client.patchDiscTitles(
      "dvd1-abc",
      [{ title_index: 0, season_number: 1, episode_number: 1 }],
      "Map ep 1",
    );
    await client.getDiscEdits("dvd1-abc");
    await client.flagDispute("dvd1-abc", "Wrong release");
    await client.resolveDispute("dvd1-abc", "verify", "Confirmed");
    await client.getDiscVotes("dvd1-abc");
    await client.voteDisc("dvd1-abc", "approve", "Looks good");
    await client.listDisputed({ limit: 10, offset: 20 });
    await client.createSet({ release_id: "rel-1", total_discs: 2 });
    await client.searchSets("Matrix", 1);
    await client.getSet("set-1");
    await client.patchSet("set-1", { total_discs: 3 });
    await client.getStats();
    await client.getSyncHead();
    await client.getSyncDiff(42, 100);
    await client.getSyncSnapshot();

    assert.equal(calls.length, 23);
    assert.equal(calls[0].url, "https://api.example.org/health");
    assert.equal(calls[1].url, "https://api.example.org/v1/auth/me");
    assert.equal(calls[1].headers["Authorization"], "Bearer test-jwt");
    assert.equal(calls[2].url, "https://api.example.org/v1/disc/dvd1-abc");
    assert.equal(
      calls[3].url,
      "https://api.example.org/v1/disc/upc/012345678905",
    );
    assert.equal(
      calls[4].url,
      "https://api.example.org/v1/search?q=Matrix&type=movie&year=1999&page=2",
    );
    assert.equal(calls[5].method, "POST");
    assert.equal(calls[5].url, "https://api.example.org/v1/disc");
    assert.equal(calls[6].url, "https://api.example.org/v1/disc/register");
    assert.equal(calls[7].method, "PATCH");
    assert.equal(calls[8].url, "https://api.example.org/v1/disc/dvd1-abc/titles");
    assert.deepEqual(calls[8].body, {
      titles: [{ title_index: 0, season_number: 1, episode_number: 1 }],
      edit_note: "Map ep 1",
    });
    assert.equal(calls[9].url, "https://api.example.org/v1/disc/dvd1-abc/edits");
    assert.equal(
      calls[10].url,
      "https://api.example.org/v1/disc/dvd1-abc/dispute",
    );
    assert.equal(
      calls[11].url,
      "https://api.example.org/v1/disc/dvd1-abc/resolve",
    );
    assert.equal(calls[12].url, "https://api.example.org/v1/disc/dvd1-abc/votes");
    assert.equal(calls[13].url, "https://api.example.org/v1/disc/dvd1-abc/vote");
    assert.equal(
      calls[14].url,
      "https://api.example.org/v1/disc/disputed?limit=10&offset=20",
    );
    assert.equal(calls[15].url, "https://api.example.org/v1/set");
    assert.equal(calls[16].url, "https://api.example.org/v1/set?q=Matrix&page=1");
    assert.equal(calls[17].url, "https://api.example.org/v1/set/set-1");
    assert.equal(calls[18].method, "PATCH");
    assert.equal(calls[19].url, "https://api.example.org/v1/stats");
    assert.equal(calls[20].url, "https://api.example.org/v1/sync/head");
    assert.equal(
      calls[21].url,
      "https://api.example.org/v1/sync/diff?since=42&limit=100",
    );
    assert.equal(calls[22].url, "https://api.example.org/v1/sync/snapshot");
  });

  it("returns null on 404 for lookupDisc and throws OvidApiError on other HTTP errors", async () => {
    const notFoundMock = createMockFetch(404, {
      error: "not_found",
      message: "Disc not found",
    });
    const client404 = new OvidClient({ fetch: notFoundMock.fetch });
    assert.equal(await client404.lookupDisc("dvd1-missing"), null);

    const errMock = createMockFetch(422, {
      request_id: "req-123",
      error: "validation_error",
      message: "Invalid episode range",
    });
    const clientErr = new OvidClient({ fetch: errMock.fetch });
    await assert.rejects(
      () => clientErr.patchDiscTitles("dvd1-abc", []),
      (err: unknown) => {
        assert(err instanceof OvidApiError);
        assert.equal(err.status, 422);
        assert.equal(err.code, "validation_error");
        assert.equal(err.requestId, "req-123");
        assert.match(err.message, /Invalid episode range/);
        return true;
      },
    );
  });
});
