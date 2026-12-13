"use client";

import { useState } from "react";
import Button from "@/components/Button";
import ProviderIcon, {
  providerButtonClasses,
  providerLabel,
} from "@/components/ProviderIcon";

export { providerLabel };

const LINKABLE_PROVIDERS = ["github", "google", "apple"];

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

interface ProviderListProps {
  providers: string[];
  onUnlink: (provider: string) => void;
  unlinking?: string | null;
  onLink?: (provider: string, domain?: string) => void;
  linking?: string | null;
}

export default function ProviderList({
  providers,
  onUnlink,
  unlinking = null,
  onLink,
  linking = null,
}: ProviderListProps) {
  const [mastodonDomain, setMastodonDomain] = useState("");
  const singleProvider = providers.length <= 1;
  const candidates = onLink
    ? LINKABLE_PROVIDERS.filter((provider) => !providers.includes(provider))
    : [];
  const showMastodon = Boolean(onLink && !providers.includes("mastodon"));

  if (providers.length === 0 && candidates.length === 0 && !showMastodon) {
    return (
      <p className="text-sm text-neutral-500" data-testid="no-providers">
        No linked providers.
      </p>
    );
  }

  return (
    <div>
      {providers.length === 0 ? (
        <p className="text-sm text-neutral-500 mb-3" data-testid="no-providers">
          No linked providers.
        </p>
      ) : (
        <ul className="space-y-2" data-testid="provider-list">
          {providers.map((provider) => (
            <li
              key={provider}
              className="flex items-center justify-between rounded-md border border-neutral-200 px-3.5 py-2.5 dark:border-neutral-800"
              data-testid={`provider-${provider}`}
            >
              <span className="flex items-center gap-2.5 text-sm font-medium">
                <ProviderIcon provider={provider} />
                <span>{providerLabel(provider)}</span>
                <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                  Connected
                </span>
              </span>
              <Button
                variant="ghost"
                onClick={() => onUnlink(provider)}
                disabled={singleProvider || unlinking === provider}
                data-testid={`unlink-${provider}`}
              >
                {unlinking === provider ? "Unlinking…" : "Unlink"}
              </Button>
            </li>
          ))}
        </ul>
      )}

      {onLink && (candidates.length > 0 || showMastodon) && (
        <div className="mt-6" data-testid="linkable-provider-list">
          <h3 className="mb-3 text-sm font-semibold text-neutral-700 dark:text-neutral-300">
            Add a login method
          </h3>
          <div className="flex flex-col gap-2.5">
            {candidates.map((provider) => (
              <div key={provider} data-testid={`linkable-provider-${provider}`}>
                <button
                  type="button"
                  onClick={() => onLink(provider)}
                  disabled={linking === provider}
                  data-testid={`link-${provider}`}
                  className={`inline-flex w-full items-center justify-center gap-2.5 rounded-md border px-4 py-2.5 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-neutral-950 disabled:cursor-not-allowed disabled:opacity-50 ${providerButtonClasses(provider)}`}
                >
                  <ProviderIcon provider={provider} />
                  <span>
                    {linking === provider
                      ? "Linking…"
                      : `Continue with ${providerLabel(provider)}`}
                  </span>
                </button>
              </div>
            ))}

            {showMastodon && (
              <div
                data-testid="linkable-provider-mastodon"
                className="rounded-md border border-neutral-200 p-3 dark:border-neutral-800"
              >
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const trimmed = mastodonDomain.trim();
                    if (!trimmed) return;
                    onLink("mastodon", trimmed);
                  }}
                  className="flex flex-col gap-2 sm:flex-row sm:items-center"
                >
                  <input
                    type="text"
                    value={mastodonDomain}
                    onChange={(e) => setMastodonDomain(e.target.value)}
                    placeholder="mastodon.social"
                    aria-label="Mastodon instance domain"
                    data-testid="mastodon-domain-input"
                    className="min-w-0 flex-1 rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-900 placeholder:text-neutral-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
                  />
                  <button
                    type="submit"
                    disabled={linking === "mastodon" || !mastodonDomain.trim()}
                    data-testid="link-mastodon"
                    className={`inline-flex items-center justify-center gap-2.5 rounded-md border px-4 py-2 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-neutral-950 disabled:cursor-not-allowed disabled:opacity-50 ${providerButtonClasses("mastodon")}`}
                  >
                    <ProviderIcon provider="mastodon" />
                    <span>
                      {linking === "mastodon" ? "Linking…" : "Continue with Mastodon"}
                    </span>
                  </button>
                </form>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
