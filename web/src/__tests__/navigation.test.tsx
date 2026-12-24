import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import NavBar from "@/components/NavBar";
import Footer from "@/components/Footer";

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: null, token: null, loading: false, logout: vi.fn() }),
}));

const GITHUB_URL = "https://github.com/The-Artificer-of-Ciphers-LLC/OVID";
const SPONSOR_URL = "https://github.com/sponsors/trek-e";
const DOCS_URL = "https://docs.oviddb.org/";

describe("NavBar GitHub link", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders a visible, accessible external GitHub repository link", () => {
    render(<NavBar />);
    const link = screen.getByRole("link", { name: "OVID on GitHub" });
    expect(link).toBeVisible();
    expect(link).toHaveAttribute("href", GITHUB_URL);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("renders the Docs link between Stats and GitHub", () => {
    render(<NavBar />);
    const docsLink = screen.getByRole("link", { name: "OVID Documentation" });
    expect(docsLink).toBeVisible();
    expect(docsLink).toHaveTextContent("Docs");
    expect(docsLink).toHaveAttribute("href", DOCS_URL);
    expect(docsLink).toHaveAttribute("target", "_blank");
    expect(docsLink).toHaveAttribute("rel", "noopener noreferrer");

    const links = screen.getAllByRole("link");
    const statsIndex = links.findIndex((el) => el.textContent === "Stats");
    const docsIndex = links.indexOf(docsLink);
    const githubIndex = links.findIndex((el) => el.textContent === "GitHub");

    expect(statsIndex).toBeGreaterThan(-1);
    expect(docsIndex).toBe(statsIndex + 1);
    expect(githubIndex).toBe(docsIndex + 1);
  });
});

describe("Footer", () => {
  it("renders GitHub, Documentation, Data License (CC0 1.0), and Source License (AGPL-3.0-or-later) links", () => {
    render(<Footer />);

    const githubLink = screen.getByRole("link", { name: "GitHub" });
    expect(githubLink).toBeVisible();
    expect(githubLink).toHaveAttribute("href", GITHUB_URL);
    expect(githubLink).toHaveAttribute("target", "_blank");
    expect(githubLink).toHaveAttribute("rel", "noopener noreferrer");

    const sponsorLink = screen.getByRole("link", { name: "Sponsor" });
    expect(sponsorLink).toBeVisible();
    expect(sponsorLink).toHaveAttribute("href", SPONSOR_URL);
    expect(sponsorLink).toHaveAttribute("target", "_blank");
    expect(sponsorLink).toHaveAttribute("rel", "noopener noreferrer");

    const docsLink = screen.getByRole("link", { name: "Documentation" });
    expect(docsLink).toBeVisible();
    expect(docsLink).toHaveAttribute("href", DOCS_URL);
    expect(docsLink).toHaveAttribute("target", "_blank");
    expect(docsLink).toHaveAttribute("rel", "noopener noreferrer");

    const dataLicenseLink = screen.getByRole("link", { name: /CC0 1\.0/i });
    expect(dataLicenseLink).toBeVisible();
    expect(dataLicenseLink).toHaveAttribute("target", "_blank");
    expect(dataLicenseLink).toHaveAttribute("rel", "noopener noreferrer");

    const sourceLicenseLink = screen.getByRole("link", { name: /AGPL-3\.0-or-later/i });
    expect(sourceLicenseLink).toBeVisible();
    expect(sourceLicenseLink).toHaveAttribute("target", "_blank");
    expect(sourceLicenseLink).toHaveAttribute("rel", "noopener noreferrer");
  });
});
