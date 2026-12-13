"use client";

import Link from "next/link";
import { useState } from "react";
import { useAuth } from "@/lib/auth";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function callbackUrl(): string {
  return typeof window !== "undefined"
    ? `${window.location.origin}/auth/callback`
    : "http://localhost:3000/auth/callback";
}

export default function NavBar() {
  const { user, loading, logout } = useAuth();
  const [loginOpen, setLoginOpen] = useState(false);
  const [mastodonDomain, setMastodonDomain] = useState("");

  function providerUrl(provider: string, extra?: Record<string, string>): string {
    const params = new URLSearchParams({ web_redirect_uri: callbackUrl(), ...extra });
    return `${API_URL}/v1/auth/${provider}/login?${params.toString()}`;
  }

  return (
    <nav className="border-b border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-950">
      <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
        <Link href="/" className="flex items-center gap-2 text-lg font-bold tracking-tight">
          <span className="text-blue-600">◉</span> OVID
        </Link>

        <div className="relative flex items-center gap-4 text-sm">
          <Link href="/" className="hover:text-blue-600 transition-colors">
            Search
          </Link>
          <Link href="/sets" className="hover:text-blue-600 transition-colors">
            Sets
          </Link>
          <Link href="/submit" className="hover:text-blue-600 transition-colors">
            Submit
          </Link>
          <Link href="/disputes" className="hover:text-blue-600 transition-colors">
            Disputes
          </Link>
          <Link href="/stats" className="hover:text-blue-600 transition-colors">
            Stats
          </Link>
          <a
            href="https://github.com/The-Artificer-of-Ciphers-LLC/OVID"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="OVID on GitHub"
            className="hover:text-blue-600 transition-colors"
          >
            GitHub
          </a>

          {loading ? (
            <span className="text-neutral-400 text-xs">…</span>
          ) : user ? (
            <div className="flex items-center gap-3">
              <Link href="/settings" className="hover:text-blue-600 transition-colors">
                {user.display_name ?? user.username}
              </Link>
              <button
                onClick={logout}
                className="rounded bg-neutral-100 px-2 py-1 text-xs hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700 transition-colors"
              >
                Logout
              </button>
            </div>
          ) : (
            <div>
              <button
                type="button"
                onClick={() => setLoginOpen((prev) => !prev)}
                className="rounded bg-blue-600 px-3 py-1 text-xs font-medium text-white hover:bg-blue-700 transition-colors"
              >
                Login
              </button>
              {loginOpen && (
                <div
                  role="dialog"
                  aria-label="Sign in options"
                  className="absolute right-0 top-10 z-50 w-64 rounded-lg border border-neutral-200 bg-white p-3 shadow-lg dark:border-neutral-800 dark:bg-neutral-950"
                >
                  <p className="mb-2 text-xs font-semibold text-neutral-500">Sign in with</p>
                  <div className="flex flex-col gap-1.5">
                    <a
                      href={providerUrl("github")}
                      className="rounded border border-neutral-200 px-2.5 py-1.5 text-xs hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-900"
                    >
                      GitHub
                    </a>
                    <a
                      href={providerUrl("google")}
                      className="rounded border border-neutral-200 px-2.5 py-1.5 text-xs hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-900"
                    >
                      Google
                    </a>
                    <a
                      href={providerUrl("apple")}
                      className="rounded border border-neutral-200 px-2.5 py-1.5 text-xs hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-900"
                    >
                      Apple
                    </a>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (!mastodonDomain.trim()) return;
                        window.location.assign(providerUrl("mastodon", { domain: mastodonDomain.trim() }));
                      }}
                      className="mt-1 flex gap-1"
                    >
                      <input
                        type="text"
                        value={mastodonDomain}
                        onChange={(e) => setMastodonDomain(e.target.value)}
                        placeholder="mastodon.social"
                        aria-label="Mastodon instance domain"
                        className="min-w-0 flex-1 rounded border border-neutral-300 px-2 py-1 text-xs dark:border-neutral-700 dark:bg-neutral-900"
                      />
                      <button
                        type="submit"
                        className="rounded bg-neutral-800 px-2 py-1 text-xs text-white dark:bg-neutral-700"
                      >
                        Go
                      </button>
                    </form>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </nav>
  );
}
