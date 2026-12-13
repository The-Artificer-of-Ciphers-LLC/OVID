import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type {
  DiscLookupResponse,
  DiscVoteSummaryResponse,
  DisputedDiscsResponse,
} from "@/lib/api";

const mockRefresh = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: mockRefresh, push: vi.fn() }),
  notFound: vi.fn(),
}));

const mockUseAuth = vi.fn();
vi.mock("@/lib/auth", () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getDiscVotes: vi.fn(),
    castDiscVote: vi.fn(),
    getDisputedDiscs: vi.fn(),
    getDisc: vi.fn(),
    getDiscEdits: vi.fn(),
    resolveDispute: vi.fn(),
  };
});

import DisputeVoting from "@/components/DisputeVoting";
import DisputeResolver from "@/components/DisputeResolver";
import DisputesPage from "@/app/disputes/page";
import DiscDetailPage from "@/app/disc/[fingerprint]/page";
import {
  getDiscVotes,
  castDiscVote,
  getDisputedDiscs,
  getDisc,
  getDiscEdits,
  resolveDispute,
} from "@/lib/api";

const baseSummary: DiscVoteSummaryResponse = {
  request_id: "req-1",
  fingerprint: "fp-disputed-1",
  status: "disputed",
  quorum_required: 3,
  weight_threshold: 3,
  approve_count: 1,
  reject_count: 1,
  abstain_count: 0,
  approve_weight: 2,
  reject_weight: 1,
  total_voters: 2,
  auto_resolved: false,
  resolved_action: null,
  votes: [
    {
      user_id: "u-1",
      username: "alice",
      display_name: "Alice Smith",
      role: "trusted",
      vote: "approve",
      weight: 2,
      rationale: "Matches verified pressing",
      created_at: "2026-12-01T10:00:00Z",
      updated_at: "2026-12-01T10:00:00Z",
    },
    {
      user_id: "u-2",
      username: "bob",
      display_name: null,
      role: "contributor",
      vote: "reject",
      weight: 1,
      rationale: null,
      created_at: "2026-12-01T11:00:00Z",
      updated_at: "2026-12-01T11:00:00Z",
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  mockUseAuth.mockReturnValue({
    user: null,
    token: null,
    loading: false,
    logout: vi.fn(),
  });
});

describe("DisputeVoting", () => {
  it("fetches and renders vote tallies and quorum progress", async () => {
    vi.mocked(getDiscVotes).mockResolvedValueOnce(baseSummary);

    render(<DisputeVoting fingerprint="fp-disputed-1" />);

    await waitFor(() => {
      expect(screen.getByTestId("vote-tallies")).toBeTruthy();
    });

    expect(getDiscVotes).toHaveBeenCalledWith("fp-disputed-1");
    expect(screen.getByTestId("quorum-progress")).toHaveTextContent("2 / 3 voters");
    expect(screen.getByTestId("approve-tally")).toHaveTextContent("2 / 3 (1 vote)");
    expect(screen.getByTestId("reject-tally")).toHaveTextContent("1 / 3 (1 vote)");
    expect(screen.getByText("0 abstain")).toBeTruthy();
  });

  it("renders voter list with role badges and rationales", async () => {
    render(<DisputeVoting fingerprint="fp-disputed-1" initialSummary={baseSummary} />);

    const voterList = screen.getByTestId("voter-list");
    expect(voterList).toBeTruthy();
    expect(screen.getByText("Alice Smith")).toBeTruthy();
    expect(screen.getByText("trusted")).toBeTruthy();
    expect(screen.getByText("Matches verified pressing")).toBeTruthy();
    expect(screen.getByText("bob")).toBeTruthy();
    expect(screen.getByText("contributor")).toBeTruthy();
    expect(screen.getByText("weight 2")).toBeTruthy();
    expect(screen.getByText("weight 1")).toBeTruthy();
  });

  it("shows sign-in prompt and hides vote buttons when unauthenticated", () => {
    render(<DisputeVoting fingerprint="fp-disputed-1" initialSummary={baseSummary} />);

    expect(screen.getByText("Sign in to cast a vote on this dispute.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Abstain" })).toBeNull();
  });

  it("casts a vote with rationale and does not call router.refresh when auto_resolved is false", async () => {
    mockUseAuth.mockReturnValue({
      user: { id: "u-3", username: "carol", display_name: "Carol", role: "contributor" },
      token: "tok-123",
      loading: false,
      logout: vi.fn(),
    });

    const updatedSummary: DiscVoteSummaryResponse = {
      ...baseSummary,
      abstain_count: 1,
      total_voters: 3,
      auto_resolved: false,
      votes: [
        ...baseSummary.votes,
        {
          user_id: "u-3",
          username: "carol",
          display_name: "Carol",
          role: "contributor",
          vote: "abstain",
          weight: 1,
          rationale: "Need more info",
          created_at: "2026-12-01T12:00:00Z",
          updated_at: "2026-12-01T12:00:00Z",
        },
      ],
    };
    vi.mocked(castDiscVote).mockResolvedValueOnce(updatedSummary);

    render(<DisputeVoting fingerprint="fp-disputed-1" initialSummary={baseSummary} />);

    const input = screen.getByLabelText("Vote rationale");
    fireEvent.change(input, { target: { value: "Need more info" } });
    fireEvent.click(screen.getByRole("button", { name: "Abstain" }));

    await waitFor(() => {
      expect(castDiscVote).toHaveBeenCalledWith(
        "fp-disputed-1",
        "abstain",
        "Need more info",
        "tok-123",
      );
    });

    expect(screen.getByTestId("quorum-progress")).toHaveTextContent("3 / 3 voters");
    expect(screen.getByText("Need more info")).toBeTruthy();
    expect(mockRefresh).not.toHaveBeenCalled();
  });

  it("calls router.refresh() when castDiscVote returns auto_resolved: true", async () => {
    mockUseAuth.mockReturnValue({
      user: { id: "u-3", username: "carol", display_name: "Carol", role: "trusted" },
      token: "tok-123",
      loading: false,
      logout: vi.fn(),
    });

    const resolvedSummary: DiscVoteSummaryResponse = {
      ...baseSummary,
      status: "verified",
      approve_count: 2,
      approve_weight: 4,
      total_voters: 3,
      auto_resolved: true,
      resolved_action: "verify",
    };
    vi.mocked(castDiscVote).mockResolvedValueOnce(resolvedSummary);

    render(<DisputeVoting fingerprint="fp-disputed-1" initialSummary={baseSummary} />);

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(mockRefresh).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByTestId("vote-auto-resolved")).toHaveTextContent(
      "Auto-resolved: verify",
    );
  });
});

describe("DisputesPage", () => {
  it("renders compact vote tally badges per disputed disc with graceful fallback", async () => {
    const disputed: DisputedDiscsResponse = {
      request_id: "req-d",
      total: 2,
      limit: 50,
      offset: 0,
      results: [
        {
          request_id: "r1",
          fingerprint: "fp-aaa111222333444",
          format: "Blu-ray",
          status: "disputed",
          confidence: "low",
          region_code: "A",
          upc: null,
          edition_name: null,
          disc_number: 1,
          total_discs: 1,
          submitted_by: null,
          verified_by: null,
          release: {
            title: "Disputed Movie One",
            year: 2020,
            content_type: "movie",
            tmdb_id: null,
            imdb_id: null,
          },
          titles: [],
          disc_set: null,
        },
        {
          request_id: "r2",
          fingerprint: "fp-bbb111222333444",
          format: "DVD",
          status: "disputed",
          confidence: "low",
          region_code: "1",
          upc: null,
          edition_name: null,
          disc_number: 1,
          total_discs: 1,
          submitted_by: null,
          verified_by: null,
          release: {
            title: "Disputed Movie Two",
            year: 2021,
            content_type: "movie",
            tmdb_id: null,
            imdb_id: null,
          },
          titles: [],
          disc_set: null,
        },
      ],
    };

    vi.mocked(getDisputedDiscs).mockResolvedValueOnce(disputed);
    vi.mocked(getDiscVotes).mockImplementation(async (fp: string) => {
      if (fp === "fp-aaa111222333444") {
        return {
          ...baseSummary,
          fingerprint: fp,
          approve_count: 2,
          reject_count: 1,
          total_voters: 3,
          quorum_required: 3,
        };
      }
      throw new Error("Network error");
    });

    const ui = await DisputesPage();
    render(ui);

    expect(screen.getByText("Disputed Movie One")).toBeTruthy();
    expect(screen.getByText("Disputed Movie Two")).toBeTruthy();

    const tally = screen.getByTestId("dispute-tally-fp-aaa111222333444");
    expect(tally).toHaveTextContent("2 approve");
    expect(tally).toHaveTextContent("1 reject");
    expect(tally).toHaveTextContent("3/3 voters");

    expect(screen.queryByTestId("dispute-tally-fp-bbb111222333444")).toBeNull();
  });
});

describe("DiscDetailPage DisputeVoting integration", () => {
  const baseDisc: DiscLookupResponse = {
    request_id: "req-disc",
    fingerprint: "fp-disputed-1",
    format: "Blu-ray",
    status: "disputed",
    confidence: "low",
    region_code: "A",
    upc: null,
    edition_name: null,
    disc_number: 1,
    total_discs: 1,
    submitted_by: null,
    verified_by: null,
    release: {
      title: "Some Disputed Film",
      year: 2022,
      content_type: "movie",
      tmdb_id: null,
      imdb_id: null,
    },
    titles: [],
    disc_set: null,
  };

  it("renders DisputeVoting when disc.status is disputed", async () => {
    vi.mocked(getDisc).mockResolvedValueOnce(baseDisc);
    vi.mocked(getDiscEdits).mockResolvedValueOnce({
      request_id: "req-e",
      fingerprint: "fp-disputed-1",
      edits: [],
    });
    vi.mocked(getDiscVotes).mockResolvedValueOnce(baseSummary);

    const ui = await DiscDetailPage({
      params: Promise.resolve({ fingerprint: "fp-disputed-1" }),
    });
    render(ui);

    expect(screen.getByTestId("dispute-voting")).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByTestId("vote-tallies")).toBeTruthy();
    });
  });

  it("does not render DisputeVoting when disc.status is verified", async () => {
    vi.mocked(getDisc).mockResolvedValueOnce({ ...baseDisc, status: "verified" });
    vi.mocked(getDiscEdits).mockResolvedValueOnce({
      request_id: "req-e",
      fingerprint: "fp-disputed-1",
      edits: [],
    });

    const ui = await DiscDetailPage({
      params: Promise.resolve({ fingerprint: "fp-disputed-1" }),
    });
    render(ui);

    expect(screen.queryByTestId("dispute-voting")).toBeNull();
  });
});

describe("DisputeResolver", () => {
  it("allows original submitter to revert to unverified with quick presets", async () => {
    mockUseAuth.mockReturnValue({
      user: { id: "owner-1", username: "owner", role: "contributor" },
      token: "tok-owner",
      loading: false,
      logout: vi.fn(),
    });
    vi.mocked(resolveDispute).mockResolvedValueOnce({
      request_id: "req-1",
      status: "unverified",
      message: "Dispute resolved",
    });

    render(
      <DisputeResolver
        fingerprint="fp-disputed-1"
        submittedBy="owner-1"
      />,
    );

    expect(screen.queryByText("Mark Verified")).toBeNull();
    const revertBtn = screen.getByText("Revert to Unverified (Bad Import Fixed)");
    expect(revertBtn).toBeTruthy();

    fireEvent.click(screen.getByText("Bad import fixed"));
    fireEvent.click(revertBtn);

    await waitFor(() => {
      expect(resolveDispute).toHaveBeenCalledWith(
        "fp-disputed-1",
        "reject",
        "tok-owner",
        "Bad import fixed",
      );
    });
  });

  it("renders both Mark Verified and Revert to Unverified for trusted/admin users", () => {
    mockUseAuth.mockReturnValue({
      user: { id: "admin-1", username: "admin", role: "admin" },
      token: "tok-admin",
      loading: false,
      logout: vi.fn(),
    });

    render(
      <DisputeResolver
        fingerprint="fp-disputed-1"
        submittedBy="owner-1"
      />,
    );

    expect(screen.getByText("Mark Verified")).toBeTruthy();
    expect(screen.getByText("Revert to Unverified")).toBeTruthy();
  });
});
