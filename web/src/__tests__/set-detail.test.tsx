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
      id: "set-uuid-1",
      release_id: "rel-uuid-1",
      edition_name: "Blu-Ray + DVD + Digital Copy",
      total_discs: 3,
      discs: [
        { fingerprint: "bd2-111", format: "Blu-ray", disc_number: 1, status: "unverified" },
        { fingerprint: "dvd1-222", format: "DVD", disc_number: 2, status: "unverified" },
      ],
    });
    vi.mocked(patchSet).mockResolvedValueOnce({
      id: "set-uuid-1",
      release_id: "rel-uuid-1",
      edition_name: "Blu-Ray + DVD + Digital Copy",
      total_discs: 2,
      discs: [
        { fingerprint: "bd2-111", format: "Blu-ray", disc_number: 1, status: "unverified" },
        { fingerprint: "dvd1-222", format: "DVD", disc_number: 2, status: "unverified" },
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
});
