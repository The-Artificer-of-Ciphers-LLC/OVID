import Link from "next/link";
import { getDisputedDiscs, getDiscVotes, type DiscVoteSummaryResponse } from "@/lib/api";

export const dynamic = "force-dynamic";
export const metadata = { title: "Disputed Discs — OVID" };

export default async function DisputesPage() {
  let data;
  try {
    data = await getDisputedDiscs();
  } catch {
    data = { results: [], total: 0, limit: 50, offset: 0, request_id: "" };
  }

  const tallies = new Map<string, DiscVoteSummaryResponse>();
  if (data.results.length > 0) {
    const settled = await Promise.allSettled(
      data.results.map(async (disc) => ({
        fingerprint: disc.fingerprint,
        summary: await getDiscVotes(disc.fingerprint),
      })),
    );
    for (const item of settled) {
      if (item.status === "fulfilled") {
        tallies.set(item.value.fingerprint, item.value.summary);
      }
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <h1 className="text-2xl font-bold mb-2">Disputed Discs</h1>
      <p className="text-sm text-neutral-500 mb-6">
        {data.total} disc{data.total !== 1 ? "s" : ""} awaiting resolution
      </p>
      {data.results.length === 0 ? (
        <p className="text-neutral-400">No disputed discs.</p>
      ) : (
        <ul className="space-y-3">
          {data.results.map((disc) => {
            const tally = tallies.get(disc.fingerprint);
            return (
              <li
                key={disc.fingerprint}
                className="rounded border border-neutral-200 dark:border-neutral-800 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Link
                    href={`/disc/${disc.fingerprint}`}
                    className="font-medium hover:text-blue-600 transition-colors"
                  >
                    {disc.release?.title ?? disc.fingerprint}
                  </Link>
                  {tally && (
                    <div
                      className="flex flex-wrap items-center gap-2 text-xs"
                      data-testid={`dispute-tally-${disc.fingerprint}`}
                    >
                      <span className="rounded bg-green-100 px-1.5 py-0.5 font-medium text-green-800 dark:bg-green-900 dark:text-green-200">
                        {tally.approve_count} approve
                      </span>
                      <span className="rounded bg-red-100 px-1.5 py-0.5 font-medium text-red-800 dark:bg-red-900 dark:text-red-200">
                        {tally.reject_count} reject
                      </span>
                      <span className="rounded bg-neutral-100 px-1.5 py-0.5 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300">
                        {tally.total_voters}/{tally.quorum_required} voters
                      </span>
                    </div>
                  )}
                </div>
                <div className="mt-1 text-xs text-neutral-500 flex gap-3">
                  <span>{disc.format}</span>
                  {disc.release?.year && <span>{disc.release.year}</span>}
                  <span className="font-mono">
                    {disc.fingerprint.slice(0, 16)}…
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
