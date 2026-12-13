import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import DiscStructure, { formatEpisodeCode } from "@/components/DiscStructure";
import EpisodeMapper from "@/components/EpisodeMapper";
import type { DiscLookupResponse, TitleResponse } from "@/lib/api";

const mockUseAuth = vi.fn();

vi.mock("@/lib/auth", () => ({
  useAuth: () => mockUseAuth(),
}));

const mockPatchDiscTitles = vi.fn();
const mockGetDisc = vi.fn();
const mockGetDiscEdits = vi.fn();

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    patchDiscTitles: (...args: unknown[]) => mockPatchDiscTitles(...args),
    getDisc: (...args: unknown[]) => mockGetDisc(...args),
    getDiscEdits: (...args: unknown[]) => mockGetDiscEdits(...args),
  };
});

import DiscDetailPage from "@/app/disc/[fingerprint]/page";

function makeTitle(overrides: Partial<TitleResponse> = {}): TitleResponse {
  return {
    title_index: 1,
    is_main_feature: false,
    title_type: "episode",
    display_name: "Title 1",
    duration_secs: 2640,
    chapter_count: 6,
    season_number: null,
    episode_number: null,
    episode_end_number: null,
    episode_name: null,
    tmdb_episode_id: null,
    audio_tracks: [],
    subtitle_tracks: [],
    chapters: [],
    ...overrides,
  };
}

function makeDisc(overrides: Partial<DiscLookupResponse> = {}): DiscLookupResponse {
  return {
    request_id: "req-tv",
    fingerprint: "bd2-tv-s01d01",
    format: "Blu-ray",
    status: "verified",
    confidence: "high",
    region_code: "A",
    upc: null,
    edition_name: "Season 1",
    disc_number: 1,
    total_discs: 4,
    submitted_by: null,
    verified_by: null,
    release: {
      title: "The Expanse",
      year: 2015,
      content_type: "tv_series",
      tmdb_id: 63639,
      imdb_id: null,
    },
    titles: [
      makeTitle({
        title_index: 1,
        season_number: 1,
        episode_number: 1,
        episode_end_number: 2,
        episode_name: "Dulcinea / The Big Empty",
      }),
      makeTitle({
        title_index: 2,
        season_number: 1,
        episode_number: 3,
        episode_name: "Remember the Cant",
      }),
    ],
    fingerprint_aliases: [],
    disc_set: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockUseAuth.mockReturnValue({
    user: { id: "u1", username: "trekkie", display_name: "Trekkie", role: "contributor" },
    token: "tok-tv-123",
    loading: false,
    logout: vi.fn(),
  });
});

describe("formatEpisodeCode", () => {
  it("formats single episodes as S01E01 and specials as S00E01", () => {
    expect(formatEpisodeCode(1, 1)).toBe("S01E01");
    expect(formatEpisodeCode(0, 1)).toBe("S00E01");
    expect(formatEpisodeCode(10, 12)).toBe("S10E12");
  });

  it("formats multi-part episodes with an en-dash as S01E01–E02", () => {
    expect(formatEpisodeCode(1, 1, 2)).toBe("S01E01\u2013E02");
    expect(formatEpisodeCode(2, 9, 10)).toBe("S02E09\u2013E10");
  });

  it("returns null when season or episode is missing", () => {
    expect(formatEpisodeCode(null, 1)).toBeNull();
    expect(formatEpisodeCode(1, null)).toBeNull();
  });
});

describe("DiscStructure & DiscDetailPage — episode badges", () => {
  it("renders S01E01 and multi-part S01E01–E02 badges and episode names", () => {
    const titles: TitleResponse[] = [
      makeTitle({
        title_index: 1,
        season_number: 1,
        episode_number: 1,
        episode_end_number: 2,
        episode_name: "Encounter at Farpoint",
      }),
      makeTitle({
        title_index: 2,
        season_number: 1,
        episode_number: 3,
        episode_name: "The Naked Now",
      }),
      makeTitle({
        title_index: 3,
        title_type: "extra",
        display_name: "Deleted Scenes",
      }),
    ];

    render(<DiscStructure titles={titles} />);

    expect(screen.getByTestId("episode-badge-1").textContent).toBe("S01E01\u2013E02");
    expect(screen.getByText("Encounter at Farpoint")).toBeInTheDocument();
    expect(screen.getByTestId("episode-badge-2").textContent).toBe("S01E03");
    expect(screen.getByText("The Naked Now")).toBeInTheDocument();
    expect(screen.queryByTestId("episode-badge-3")).toBeNull();
  });

  it("renders title-type badges without Unmapped pill for labeled non-TMDB titles", () => {
    const titles: TitleResponse[] = [
      makeTitle({
        title_index: 1,
        season_number: 23,
        episode_number: 1,
        episode_name: "The Mysterious Planet (Part 1)",
      }),
      makeTitle({
        title_index: 2,
        title_type: "extra",
        display_name: "Studio & Location Footage",
      }),
      makeTitle({
        title_index: 3,
        title_type: "documentary",
        display_name: "Making-of Documentary",
      }),
      makeTitle({
        title_index: 4,
        title_type: "behind_the_scenes",
        display_name: "Behind the Sofa",
      }),
    ];

    render(<DiscStructure titles={titles} />);

    expect(screen.getByTestId("title-type-badge-2")).toHaveTextContent("Extra");
    expect(screen.getByTestId("title-type-badge-3")).toHaveTextContent("Documentary");
    expect(screen.getByTestId("title-type-badge-4")).toHaveTextContent("Behind the Scenes");
    expect(screen.queryByText("Unmapped")).toBeNull();
  });

  it("renders episode badges and EpisodeMapper on DiscDetailPage when verified with titles", async () => {
    const disc = makeDisc();
    mockGetDisc.mockResolvedValueOnce(disc);
    mockGetDiscEdits.mockResolvedValueOnce({
      request_id: "req-e",
      fingerprint: disc.fingerprint,
      edits: [],
    });

    const element = await DiscDetailPage({
      params: Promise.resolve({ fingerprint: disc.fingerprint }),
    });
    render(element);

    expect(screen.getByTestId("episode-badge-1").textContent).toBe("S01E01\u2013E02");
    expect(screen.getByTestId("episode-badge-2").textContent).toBe("S01E03");
    expect(screen.getByTestId("episode-mapper-toggle")).toBeInTheDocument();
  });

  it("toggles Show unmapped titles to hide and restore unmapped rows", () => {
    const titles: TitleResponse[] = [
      makeTitle({
        title_index: 1,
        season_number: 1,
        episode_number: 1,
        episode_name: "Pilot",
      }),
      makeTitle({
        title_index: 2,
        title_type: "extra",
        display_name: "Deleted Scenes",
      }),
      makeTitle({
        title_index: 3,
        title_type: "trailer",
        display_name: "Trailer",
      }),
    ];

    render(<DiscStructure titles={titles} />);

    const toggle = screen.getByTestId("toggle-unmapped-titles") as HTMLInputElement;
    expect(toggle.checked).toBe(true);
    expect(screen.getByText("Show unmapped titles (2)")).toBeInTheDocument();
    expect(screen.getAllByTestId("title-row")).toHaveLength(3);

    fireEvent.click(toggle);
    expect(toggle.checked).toBe(false);
    expect(screen.getAllByTestId("title-row")).toHaveLength(1);
    expect(screen.queryByText("Deleted Scenes")).toBeNull();
    expect(screen.queryByText("Trailer")).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.checked).toBe(true);
    expect(screen.getAllByTestId("title-row")).toHaveLength(3);
    expect(screen.getByText("Deleted Scenes")).toBeInTheDocument();
  });

  it("omits Show unmapped titles toggle when all titles are mapped or all are unmapped", () => {
    const allMapped: TitleResponse[] = [
      makeTitle({ title_index: 1, season_number: 1, episode_number: 1 }),
      makeTitle({ title_index: 2, season_number: 1, episode_number: 2 }),
    ];
    const { rerender } = render(<DiscStructure titles={allMapped} />);
    expect(screen.queryByTestId("toggle-unmapped-titles")).toBeNull();

    const allUnmapped: TitleResponse[] = [
      makeTitle({ title_index: 1, title_type: "main_feature" }),
      makeTitle({ title_index: 2, title_type: "extra" }),
    ];
    rerender(<DiscStructure titles={allUnmapped} />);
    expect(screen.queryByTestId("toggle-unmapped-titles")).toBeNull();
  });
});

describe("EpisodeMapper", () => {
  it("renders nothing when user is unauthenticated", () => {
    mockUseAuth.mockReturnValue({ user: null, token: null, loading: false, logout: vi.fn() });
    const { container } = render(
      <EpisodeMapper fingerprint="bd2-tv-s01d01" titles={[makeTitle()]} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it("submits episode mappings and edit_note via patchDiscTitles", async () => {
    const titles = [
      makeTitle({ title_index: 1, display_name: "Title 1", title_type: "episode" }),
      makeTitle({ title_index: 2, display_name: "Title 2", title_type: null }),
    ];
    const updatedDisc = makeDisc({
      titles: [
        makeTitle({
          title_index: 1,
          title_type: "episode",
          season_number: 1,
          episode_number: 1,
          episode_end_number: 2,
          episode_name: "Pilot",
        }),
        makeTitle({
          title_index: 2,
          title_type: "extra",
        }),
      ],
    });
    mockPatchDiscTitles.mockResolvedValueOnce(updatedDisc);
    const onSaved = vi.fn();

    render(
      <EpisodeMapper fingerprint="bd2-tv-s01d01" titles={titles} onSaved={onSaved} />,
    );

    fireEvent.click(screen.getByTestId("episode-mapper-toggle"));
    expect(screen.getByTestId("episode-mapper-form")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Season for title 1"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Episode for title 1"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("End episode for title 1"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Episode name for title 1"), {
      target: { value: "Pilot" },
    });
    fireEvent.change(screen.getByLabelText("Title type for title 2"), {
      target: { value: "extra" },
    });
    fireEvent.change(screen.getByLabelText("Edit Note"), {
      target: { value: "Mapped pilot 2-parter" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save Episode Mappings" }));

    await waitFor(() => {
      expect(mockPatchDiscTitles).toHaveBeenCalledWith(
        "bd2-tv-s01d01",
        {
          titles: [
            {
              title_index: 1,
              title_type: "episode",
              season_number: 1,
              episode_number: 1,
              episode_end_number: 2,
              episode_name: "Pilot",
            },
            {
              title_index: 2,
              title_type: "extra",
              season_number: null,
              episode_number: null,
              episode_end_number: null,
              episode_name: null,
            },
          ],
          edit_note: "Mapped pilot 2-parter",
        },
        "tok-tv-123",
      );
    });

    expect(screen.getByTestId("episode-mapper-success")).toHaveTextContent(
      "Episode mappings saved.",
    );
    expect(onSaved).toHaveBeenCalledWith(updatedDisc);
  });

  it("validates that season_number is required when episode_number is set", async () => {
    const titles = [makeTitle({ title_index: 1 })];
    render(<EpisodeMapper fingerprint="bd2-tv-s01d01" titles={titles} />);

    fireEvent.click(screen.getByTestId("episode-mapper-toggle"));
    fireEvent.change(screen.getByLabelText("Episode for title 1"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Episode Mappings" }));

    expect(screen.getByTestId("episode-mapper-error")).toHaveTextContent(
      "Title 1: season number is required when episode number is set.",
    );
    expect(mockPatchDiscTitles).not.toHaveBeenCalled();
  });

  it("validates that episode_end_number >= episode_number", async () => {
    const titles = [makeTitle({ title_index: 1 })];
    render(<EpisodeMapper fingerprint="bd2-tv-s01d01" titles={titles} />);

    fireEvent.click(screen.getByTestId("episode-mapper-toggle"));
    fireEvent.change(screen.getByLabelText("Season for title 1"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Episode for title 1"), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText("End episode for title 1"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Episode Mappings" }));

    expect(screen.getByTestId("episode-mapper-error")).toHaveTextContent(
      "Title 1: end episode must be >= episode number.",
    );
    expect(mockPatchDiscTitles).not.toHaveBeenCalled();
  });

  it("renders Duration column, filters All / Mapped / Unmapped, and submits all rows including hidden mapped rows", async () => {
    const titles = [
      makeTitle({
        title_index: 1,
        display_name: "Title 1",
        duration_secs: 3114,
        title_type: "episode",
        season_number: 1,
        episode_number: 1,
        episode_name: "Mapped Ep",
      }),
      makeTitle({
        title_index: 2,
        display_name: "Title 2",
        duration_secs: 2640,
        title_type: "episode",
      }),
    ];
    mockPatchDiscTitles.mockResolvedValueOnce(makeDisc());

    render(<EpisodeMapper fingerprint="bd2-tv-s01d01" titles={titles} />);
    fireEvent.click(screen.getByTestId("episode-mapper-toggle"));

    expect(screen.getByText("00:51:54")).toBeInTheDocument();
    expect(screen.getByText("00:44:00")).toBeInTheDocument();
    expect(screen.getByTestId("episode-filter-all")).toHaveTextContent("All (2)");
    expect(screen.getByTestId("episode-filter-mapped")).toHaveTextContent("Mapped (1)");
    expect(screen.getByTestId("episode-filter-unmapped")).toHaveTextContent("Unmapped (1)");

    // Filter to Mapped
    fireEvent.click(screen.getByTestId("episode-filter-mapped"));
    expect(screen.getByTestId("episode-mapper-row-1")).toBeInTheDocument();
    expect(screen.queryByTestId("episode-mapper-row-2")).toBeNull();

    // Filter to Unmapped and map Title 2
    fireEvent.click(screen.getByTestId("episode-filter-unmapped"));
    expect(screen.queryByTestId("episode-mapper-row-1")).toBeNull();
    expect(screen.getByTestId("episode-mapper-row-2")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Episode name for title 2"), {
      target: { value: "Newly Mapped Ep" },
    });
    fireEvent.change(screen.getByLabelText("Season for title 2"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Episode for title 2"), { target: { value: "2" } });

    expect(screen.getByTestId("episode-filter-mapped")).toHaveTextContent("Mapped (2)");
    expect(screen.getByTestId("episode-filter-unmapped")).toHaveTextContent("Unmapped (0)");
    expect(screen.getByText("No unmapped titles.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save Episode Mappings" }));

    await waitFor(() => {
      expect(mockPatchDiscTitles).toHaveBeenCalledWith(
        "bd2-tv-s01d01",
        {
          titles: [
            {
              title_index: 1,
              title_type: "episode",
              season_number: 1,
              episode_number: 1,
              episode_end_number: null,
              episode_name: "Mapped Ep",
            },
            {
              title_index: 2,
              title_type: "episode",
              season_number: 1,
              episode_number: 2,
              episode_end_number: null,
              episode_name: "Newly Mapped Ep",
            },
          ],
          edit_note: null,
        },
        "tok-tv-123",
      );
    });
  });

  it("edits display_name and title_type for non-TMDB titles in EpisodeMapper", async () => {
    const titles = [
      makeTitle({
        title_index: 1,
        display_name: "Title 1",
        title_type: "episode",
        season_number: 23,
        episode_number: 1,
        episode_name: "Part 1",
      }),
      makeTitle({
        title_index: 2,
        display_name: null,
        title_type: null,
      }),
    ];
    mockPatchDiscTitles.mockResolvedValueOnce(makeDisc());

    render(<EpisodeMapper fingerprint="bd2-tv-s01d01" titles={titles} />);
    fireEvent.click(screen.getByTestId("episode-mapper-toggle"));

    fireEvent.change(screen.getByLabelText("Display name for title 2"), {
      target: { value: "Making-of Documentary" },
    });
    fireEvent.change(screen.getByLabelText("Title type for title 2"), {
      target: { value: "documentary" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save Episode Mappings" }));

    await waitFor(() => {
      expect(mockPatchDiscTitles).toHaveBeenCalledWith(
        "bd2-tv-s01d01",
        {
          titles: [
            {
              title_index: 1,
              title_type: "episode",
              season_number: 23,
              episode_number: 1,
              episode_end_number: null,
              episode_name: "Part 1",
            },
            {
              title_index: 2,
              title_type: "documentary",
              display_name: "Making-of Documentary",
              season_number: null,
              episode_number: null,
              episode_end_number: null,
              episode_name: null,
            },
          ],
          edit_note: null,
        },
        "tok-tv-123",
      );
    });
  });
});

describe("patchDiscTitles API client", () => {
  it("sends PATCH /v1/disc/{fingerprint}/titles with auth header and JSON body", async () => {
    const { patchDiscTitles } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const fetchMock = vi.fn().mockResolvedValueOnce({
      ok: true,
      json: async () => makeDisc(),
    });
    vi.stubGlobal("fetch", fetchMock);

    try {
      await patchDiscTitles(
        "bd2-tv-s01d01",
        {
          titles: [{ title_index: 1, season_number: 1, episode_number: 1 }],
          edit_note: "Initial map",
        },
        "tok-abc",
      );

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(url).toMatch(/\/v1\/disc\/bd2-tv-s01d01\/titles$/);
      expect(init.method).toBe("PATCH");
      expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok-abc");
      expect(JSON.parse(init.body as string)).toEqual({
        titles: [{ title_index: 1, season_number: 1, episode_number: 1 }],
        edit_note: "Initial map",
      });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
