import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import DiscCard from "@/components/DiscCard";
import EditHistory from "@/components/EditHistory";
import NavBar from "@/components/NavBar";

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: null, token: null, loading: false, logout: vi.fn() }),
}));

describe("Phase 6 Web UI completeness", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("DiscCard renders clickable links to /disc/[fingerprint]", () => {
    render(
      <DiscCard
        release={{
          id: "r1",
          title: "The Matrix",
          year: 1999,
          content_type: "movie",
          tmdb_id: 603,
          disc_count: 1,
          discs: [
            {
              fingerprint: "dvdread1-abc",
              format: "DVD",
              edition_name: "10th Anniversary",
              disc_number: 1,
              status: "verified",
            },
          ],
        }}
      />,
    );

    const links = screen.getAllByRole("link");
    expect(links.some((a) => a.getAttribute("href") === "/disc/dvdread1-abc")).toBe(true);
  });

  it("EditHistory displays contributor display_name or username", () => {
    render(
      <EditHistory
        edits={[
          {
            edit_type: "edit",
            field_changed: "edition_name",
            old_value: "Standard",
            new_value: "Criterion",
            edit_note: "Fixed",
            created_at: "2026-12-07T12:00:00Z",
            user_id: "u1",
            username: "jdoe",
            display_name: "Jane Doe",
          },
        ]}
      />,
    );

    expect(screen.getByTestId("edit-actor").textContent).toContain("Jane Doe");
  });

  it("NavBar exposes multi-provider login options (GitHub, Google, Apple, Mastodon)", () => {
    render(<NavBar />);
    fireEvent.click(screen.getByRole("button", { name: "Login" }));
    expect(screen.getByRole("link", { name: "Sign in with GitHub" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sign in with Google" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sign in with Apple" })).toBeTruthy();
    expect(screen.getByLabelText("Mastodon instance domain")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sets" })).toBeTruthy();
  });
});
