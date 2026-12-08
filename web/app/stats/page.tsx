"use client";

import { useEffect, useState } from "react";
import { getStats, type StatsResponse } from "@/lib/api";

function formatNumber(n: number): string {
  return n.toLocaleString("en-US");
}

const STATUS_LABELS: Record<string, string> = {
  verified: "Verified",
  unverified: "Unverified",
  disputed: "Disputed",
  pending_identification: "Pending identification",
};

export default function StatsPage() {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getStats();
        if (!cancelled) {
          setStats(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load stats.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-12 text-sm text-red-600">
        {error}
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-12 text-sm text-neutral-400">
        Loading stats…
      </div>
    );
  }

  const formatEntries = Object.entries(stats.discs_by_format).sort(
    (a, b) => b[1] - a[1],
  );
  const statusEntries = Object.entries(stats.discs_by_status).sort(
    (a, b) => b[1] - a[1],
  );
  const hitRatePct =
    stats.disc_lookups > 0
      ? Math.round((stats.disc_lookup_hits / stats.disc_lookups) * 100)
      : 0;

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <h1 className="text-2xl font-bold tracking-tight mb-1">Database Stats</h1>
      <p className="text-sm text-neutral-500 mb-6">
        Aggregate catalog and lookup counters only — no personal data or per-user tracking.
      </p>

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 mb-8">
        <div className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <div className="text-xs font-medium text-neutral-500">Movies</div>
          <div className="mt-1 text-2xl font-bold">{formatNumber(stats.movies_count)}</div>
        </div>
        <div className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <div className="text-xs font-medium text-neutral-500">TV Shows</div>
          <div className="mt-1 text-2xl font-bold">{formatNumber(stats.tv_shows_count)}</div>
        </div>
        <div className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <div className="text-xs font-medium text-neutral-500">Discs Scanned</div>
          <div className="mt-1 text-2xl font-bold">{formatNumber(stats.total_discs)}</div>
        </div>
        <div className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <div className="text-xs font-medium text-neutral-500">Total Lookups</div>
          <div className="mt-1 text-2xl font-bold">{formatNumber(stats.total_lookups)}</div>
          {stats.disc_lookups > 0 && (
            <div className="mt-1 text-xs text-neutral-500">
              {hitRatePct}% fingerprint hit rate
            </div>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 mb-6">
        <section className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <h2 className="text-sm font-semibold mb-3">Discs by Format</h2>
          {formatEntries.length === 0 ? (
            <p className="text-sm text-neutral-500">No discs scanned yet.</p>
          ) : (
            <ul className="space-y-3">
              {formatEntries.map(([fmt, count]) => {
                const pct =
                  stats.total_discs > 0
                    ? Math.round((count / stats.total_discs) * 100)
                    : 0;
                return (
                  <li key={fmt}>
                    <div className="flex justify-between text-sm mb-1">
                      <span>{fmt}</span>
                      <span className="font-mono text-neutral-600 dark:text-neutral-300">
                        {formatNumber(count)} ({pct}%)
                      </span>
                    </div>
                    <div className="h-2 w-full rounded bg-neutral-100 dark:bg-neutral-800">
                      <div
                        className="h-2 rounded bg-blue-600"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
          <h2 className="text-sm font-semibold mb-3">Verification Status</h2>
          {statusEntries.length === 0 ? (
            <p className="text-sm text-neutral-500">No discs scanned yet.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {statusEntries.map(([status, count]) => (
                <li key={status} className="flex justify-between">
                  <span>{STATUS_LABELS[status] ?? status}</span>
                  <span className="font-mono text-neutral-600 dark:text-neutral-300">
                    {formatNumber(count)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="rounded-lg border border-neutral-200 p-4 dark:border-neutral-800">
        <h2 className="text-sm font-semibold mb-3">Indexed Structure & Activity</h2>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3 text-sm">
          <div>
            <dt className="text-neutral-500">Multi-Disc Sets</dt>
            <dd className="font-semibold">{formatNumber(stats.total_sets)}</dd>
          </div>
          <div>
            <dt className="text-neutral-500">Specials</dt>
            <dd className="font-semibold">{formatNumber(stats.specials_count)}</dd>
          </div>
          <div>
            <dt className="text-neutral-500">Disc Titles (PGCs / Playlists)</dt>
            <dd className="font-semibold">{formatNumber(stats.total_titles)}</dd>
          </div>
          <div>
            <dt className="text-neutral-500">Audio & Subtitle Tracks</dt>
            <dd className="font-semibold">{formatNumber(stats.total_tracks)}</dd>
          </div>
          <div>
            <dt className="text-neutral-500">Chapters</dt>
            <dd className="font-semibold">{formatNumber(stats.total_chapters)}</dd>
          </div>
          <div>
            <dt className="text-neutral-500">Community Edits</dt>
            <dd className="font-semibold">{formatNumber(stats.total_edits)}</dd>
          </div>
        </dl>
      </section>
    </div>
  );
}
