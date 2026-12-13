import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import SetDetailPage from "@/app/set/[id]/page";
import { getSet, patchSet } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "set-uuid-1" }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({
    user: { id: "u1", username: "trekkie", display_name: "Trekkie", role: "contributor" },
    token: "tok-123",
  }),
}));

vi.mock("@/lib/api", () => ({
  getSet: vi.fn(),
  patchSet: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("SetDetailPage — Edit Set Details", () => {
  it("edits total_discs from 3 to 2 via PATCH /v1/set/{id}", async () => {
    vi.mocked(getSet).mockResolvedValueOnce({
      request_id: "req-1",
      id: "set-uuid-1",
      release_id: "rel-uuid-1",
      edition_name: "Blu-Ray + DVD + Digital Copy",
      total_discs: 3,
      discs: [
        { fingerprint: "bd2-111", format: "Blu-ray", disc_number: 1, main_title: null, duration_secs: null, track_count: null },
        { fingerprint: "dvd1-222", format: "DVD", disc_number: 2, main_title: null, duration_secs: null, track_count: null },
      ],
    });
    vi.mocked(patchSet).mockResolvedValueOnce({
      request_id: "req-2",
      id: "set-uuid-1",
      release_id: "rel-uuid-1",
      edition_name: "Blu-Ray + DVD + Digital Copy",
      total_discs: 2,
      discs: [
        { fingerprint: "bd2-111", format: "Blu-ray", disc_number: 1, main_title: null, duration_secs: null, track_count: null },
        { fingerprint: "dvd1-222", format: "DVD", disc_number: 2, main_title: null, duration_secs: null, track_count: null },
      ],
    });

    render(<SetDetailPage />);

    await screen.findByText("2 of 3 discs linked");

    const totalInput = screen.getByLabelText("Total Discs") as HTMLInputElement;
    fireEvent.change(totalInput, { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Set Details" }));

    await waitFor(() => {
      expect(patchSet).toHaveBeenCalledWith(
        "set-uuid-1",
        { edition_name: "Blu-Ray + DVD + Digital Copy", total_discs: 2 },
        "tok-123",
      );
    });

    await screen.findByText("2 of 2 discs linked");
    expect(screen.getByText("Set details saved.")).toBeInTheDocument();
  });

  it("renders release title, Double-sided badge, and side/aspect/label badges", async () => {
    vi.mocked(getSet).mockResolvedValueOnce({
      request_id: "req-1",
      id: "set-uuid-1",
      release_id: "rel-uuid-1",
      release_title: "Blade Runner",
      release_year: 1982,
      edition_name: "The Director's Cut",
      total_discs: 2,
      discs: [
        {
          fingerprint: "dvdread1-aaa",
          format: "DVD",
          disc_number: 1,
          disc_side: 1,
          aspect_ratio: "16:9",
          disc_label: "Part 1",
          main_title: null,
          duration_secs: null,
          track_count: null,
        },
        {
          fingerprint: "dvdread1-bbb",
          format: "DVD",
          disc_number: 2,
          disc_side: 2,
          aspect_ratio: "4:3",
          disc_label: "Part 2",
          main_title: null,
          duration_secs: null,
          track_count: null,
        },
      ],
    });

    render(<SetDetailPage />);

    await screen.findByText("Blade Runner (1982)");
    expect(screen.getByText("The Director's Cut")).toBeInTheDocument();
    expect(screen.getByText("Double-sided")).toBeInTheDocument();
    expect(screen.getByText("Side A")).toBeInTheDocument();
    expect(screen.getByText("Side B")).toBeInTheDocument();
    expect(screen.getByText("Widescreen (16:9)")).toBeInTheDocument();
    expect(screen.getByText("Full Screen (4:3)")).toBeInTheDocument();
    expect(screen.getByText("Part 1")).toBeInTheDocument();
    expect(screen.getByText("Part 2")).toBeInTheDocument();
  });

  it("renders Season N and episode_range badges on TV series member discs when present", async () => {
    vi.mocked(getSet).mockResolvedValueOnce({
      request_id: "req-tv-1",
      id: "set-uuid-1",
      release_id: "rel-tv-1",
      release_title: "Star Trek: The Next Generation",
      release_year: 1987,
      edition_name: "Season 1",
      total_discs: 2,
      discs: [
        {
          fingerprint: "bd2-s1d1",
          format: "Blu-ray",
          disc_number: 1,
          season_number: 1,
          episode_range: "E01–E05",
          main_title: null,
          duration_secs: null,
          track_count: null,
        },
        {
          fingerprint: "bd2-s1d2",
          format: "Blu-ray",
          disc_number: 2,
          season_number: null,
          episode_range: null,
          main_title: null,
          duration_secs: null,
          track_count: null,
        },
      ],
    });

    render(<SetDetailPage />);

    await screen.findByText("Star Trek: The Next Generation (1987)");
    expect(screen.getByText("Season 1", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("E01–E05")).toBeInTheDocument();
  });
});
