import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import StatsPage from "@/app/stats/page";
import { getStats } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getStats: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("StatsPage", () => {
  it("renders aggregate catalog and lookup metrics", async () => {
    vi.mocked(getStats).mockResolvedValueOnce({
      request_id: "req-1",
      movies_count: 13,
      tv_shows_count: 2,
      specials_count: 0,
      total_discs: 21,
      total_sets: 6,
      total_titles: 554,
      total_tracks: 1790,
      total_chapters: 3118,
      total_edits: 25,
      total_lookups: 42,
      disc_lookups: 40,
      disc_lookup_hits: 30,
      upc_lookups: 2,
      discs_by_format: { DVD: 14, "Blu-ray": 7 },
      discs_by_status: { unverified: 19, verified: 2 },
    });

    render(<StatsPage />);

    await screen.findByText("Database Stats");
    expect(screen.getByText("13")).toBeInTheDocument();
    expect(screen.getByText("21")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("25")).toBeInTheDocument();
    expect(screen.getByText("75% fingerprint hit rate")).toBeInTheDocument();
    expect(screen.getByText("14 (67%)")).toBeInTheDocument();
    expect(screen.getByText("7 (33%)")).toBeInTheDocument();
  });

  it("renders error state if stats fetch fails", async () => {
    vi.mocked(getStats).mockRejectedValueOnce(new Error("Stats unavailable"));

    render(<StatsPage />);

    await screen.findByText("Stats unavailable");
  });
});
