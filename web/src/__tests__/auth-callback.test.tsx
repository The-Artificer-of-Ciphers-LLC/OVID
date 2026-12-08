import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import AuthCallbackPage from "@/app/auth/callback/page";
import { exchangeAuthCode } from "@/lib/api";

let mockSearchParamsData: Record<string, string> = {};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => ({
    get: (key: string) => mockSearchParamsData[key] ?? null,
  }),
}));

vi.mock("@/lib/api", () => ({
  exchangeAuthCode: vi.fn(),
}));

const replaceMock = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  mockSearchParamsData = {};

  Object.defineProperty(window, "location", {
    value: { ...window.location, replace: replaceMock },
    writable: true,
    configurable: true,
  });
});

describe("AuthCallbackPage — success", () => {
  it("exchanges the auth code for an HttpOnly session cookie and navigates to /", async () => {
    mockSearchParamsData = { code: "one-time-code-123" };
    vi.mocked(exchangeAuthCode).mockResolvedValueOnce({
      token: "jwt.abc.def",
      user: {
        id: "u1",
        username: "testuser",
        display_name: "Test User",
        role: "contributor",
        email: "test@example.com",
        email_verified: false,
      },
    });

    render(<AuthCallbackPage />);

    await waitFor(() => {
      expect(exchangeAuthCode).toHaveBeenCalledWith("one-time-code-123");
    });
    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/");
    });
  });
});

describe("AuthCallbackPage — error", () => {
  it("performs full navigation to /settings with email_conflict forwarded", async () => {
    mockSearchParamsData = { error: "email_conflict", pending_link_id: "plid-123" };

    render(<AuthCallbackPage />);

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith(
        "/settings?error=email_conflict&pending_link_id=plid-123",
      );
    });
    expect(exchangeAuthCode).not.toHaveBeenCalled();
  });

  it("performs full navigation to /settings with already_linked forwarded", async () => {
    mockSearchParamsData = { error: "already_linked" };

    render(<AuthCallbackPage />);

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/settings?error=already_linked");
    });
    expect(exchangeAuthCode).not.toHaveBeenCalled();
  });

  it("renders a friendly error message and Return home link on auth_failed", () => {
    mockSearchParamsData = { error: "auth_failed" };

    render(<AuthCallbackPage />);

    expect(
      screen.getByText("Sign-in session expired or was cancelled. Please try signing in again."),
    ).toBeInTheDocument();
    const homeLink = screen.getByRole("link", { name: "Return home" });
    expect(homeLink).toHaveAttribute("href", "/");
    expect(exchangeAuthCode).not.toHaveBeenCalled();
  });
});
