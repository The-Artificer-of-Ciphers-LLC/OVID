"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import {
  castDiscVote,
  getDiscVotes,
  type DiscVoteSummaryResponse,
} from "@/lib/api";
import Input from "@/components/Input";

interface Props {
  fingerprint: string;
  initialSummary?: DiscVoteSummaryResponse | null;
}

const VOTE_BADGE_STYLES: Record<"approve" | "reject" | "abstain", string> = {
  approve: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  reject: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200",
  abstain: "bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300",
};

const ROLE_BADGE_STYLES: Record<string, string> = {
  admin: "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200",
  editor: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  trusted: "bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200",
  contributor: "bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300",
};

export default function DisputeVoting({ fingerprint, initialSummary = null }: Props) {
  const { user, token, loading: authLoading } = useAuth();
  const router = useRouter();

  const [summary, setSummary] = useState<DiscVoteSummaryResponse | null>(initialSummary);
  const [loading, setLoading] = useState<boolean>(!initialSummary);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [rationale, setRationale] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialSummary) {
      setSummary(initialSummary);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    getDiscVotes(fingerprint)
      .then((data) => {
        if (!cancelled) {
          setSummary(data);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load votes");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [fingerprint, initialSummary]);

  async function handleVote(vote: "approve" | "reject" | "abstain") {
    if (!user) return;
    setSubmitting(true);
    setError(null);
    try {
      const updated = await castDiscVote(
        fingerprint,
        vote,
        rationale.trim() || null,
        token,
      );
      setSummary(updated);
      setRationale("");
      if (updated.auto_resolved) {
        router.refresh();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cast vote");
    } finally {
      setSubmitting(false);
    }
  }

  const currentUserVote = user && summary
    ? summary.votes.find((v) => v.user_id === user.id)?.vote ?? null
    : null;

  const quorumPct = summary
    ? Math.min(100, Math.round((summary.total_voters / Math.max(1, summary.quorum_required)) * 100))
    : 0;
  const approvePct = summary
    ? Math.min(100, Math.round((summary.approve_weight / Math.max(1, summary.weight_threshold)) * 100))
    : 0;
  const rejectPct = summary
    ? Math.min(100, Math.round((summary.reject_weight / Math.max(1, summary.weight_threshold)) * 100))
    : 0;

  return (
    <section
      className="mt-6 rounded border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-950"
      data-testid="dispute-voting"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Community Voting</h2>
        {summary?.auto_resolved && (
          <span
            className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900 dark:text-blue-200"
            data-testid="vote-auto-resolved"
          >
            Auto-resolved{summary.resolved_action ? `: ${summary.resolved_action}` : ""}
          </span>
        )}
      </div>

      {loading && (
        <p className="text-sm text-neutral-500">Loading community votes…</p>
      )}

      {error && (
        <p className="mb-3 text-sm text-red-600 dark:text-red-400" role="alert">
          {error}
        </p>
      )}

      {summary && (
        <>
          {/* Tally & Quorum Progress */}
          <div className="mb-4 grid gap-3 sm:grid-cols-3" data-testid="vote-tallies">
            <div className="rounded border border-neutral-200 bg-neutral-50 p-3 dark:border-neutral-800 dark:bg-neutral-900">
              <div className="text-xs text-neutral-500">Quorum Progress</div>
              <div className="mt-1 text-sm font-semibold" data-testid="quorum-progress">
                {summary.total_voters} / {summary.quorum_required} voters
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded bg-neutral-200 dark:bg-neutral-800">
                <div
                  className="h-full bg-blue-600 transition-all"
                  style={{ width: `${quorumPct}%` }}
                />
              </div>
              <div className="mt-1 text-xs text-neutral-500">
                {summary.abstain_count} abstain
              </div>
            </div>

            <div className="rounded border border-neutral-200 bg-neutral-50 p-3 dark:border-neutral-800 dark:bg-neutral-900">
              <div className="text-xs text-neutral-500">Approve Weight</div>
              <div className="mt-1 text-sm font-semibold text-green-700 dark:text-green-400" data-testid="approve-tally">
                {summary.approve_weight} / {summary.weight_threshold} ({summary.approve_count} vote{summary.approve_count !== 1 ? "s" : ""})
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded bg-neutral-200 dark:bg-neutral-800">
                <div
                  className="h-full bg-green-600 transition-all"
                  style={{ width: `${approvePct}%` }}
                />
              </div>
            </div>

            <div className="rounded border border-neutral-200 bg-neutral-50 p-3 dark:border-neutral-800 dark:bg-neutral-900">
              <div className="text-xs text-neutral-500">Reject Weight</div>
              <div className="mt-1 text-sm font-semibold text-red-700 dark:text-red-400" data-testid="reject-tally">
                {summary.reject_weight} / {summary.weight_threshold} ({summary.reject_count} vote{summary.reject_count !== 1 ? "s" : ""})
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded bg-neutral-200 dark:bg-neutral-800">
                <div
                  className="h-full bg-red-600 transition-all"
                  style={{ width: `${rejectPct}%` }}
                />
              </div>
            </div>
          </div>

          {/* Authenticated Voting Controls */}
          {user ? (
            <div className="mb-4 rounded border border-neutral-200 p-3 dark:border-neutral-800">
              <div className="mb-2 flex items-center justify-between text-xs text-neutral-500">
                <span>Cast your vote</span>
                {currentUserVote && (
                  <span>
                    Current vote: <strong className="capitalize">{currentUserVote}</strong>
                  </span>
                )}
              </div>
              <Input
                type="text"
                value={rationale}
                onChange={(e) => setRationale(e.target.value)}
                placeholder="Rationale (optional)"
                aria-label="Vote rationale"
                className="mb-3"
                disabled={submitting}
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleVote("approve")}
                  aria-pressed={currentUserVote === "approve"}
                  className={`rounded px-3 py-1.5 text-xs font-medium text-white transition-colors disabled:opacity-50 ${
                    currentUserVote === "approve"
                      ? "bg-green-700 ring-2 ring-green-500 ring-offset-1"
                      : "bg-green-600 hover:bg-green-700"
                  }`}
                >
                  Approve
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleVote("reject")}
                  aria-pressed={currentUserVote === "reject"}
                  className={`rounded px-3 py-1.5 text-xs font-medium text-white transition-colors disabled:opacity-50 ${
                    currentUserVote === "reject"
                      ? "bg-red-700 ring-2 ring-red-500 ring-offset-1"
                      : "bg-red-600 hover:bg-red-700"
                  }`}
                >
                  Reject
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleVote("abstain")}
                  aria-pressed={currentUserVote === "abstain"}
                  className={`rounded px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                    currentUserVote === "abstain"
                      ? "bg-neutral-300 text-neutral-900 ring-2 ring-neutral-500 ring-offset-1 dark:bg-neutral-600 dark:text-white"
                      : "bg-neutral-200 text-neutral-800 hover:bg-neutral-300 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600"
                  }`}
                >
                  Abstain
                </button>
              </div>
            </div>
          ) : (
            !authLoading && (
              <p className="mb-4 text-xs text-neutral-500">
                Sign in to cast a vote on this dispute.
              </p>
            )
          )}

          {/* Voter List */}
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-neutral-500">
              Votes ({summary.votes.length})
            </h3>
            {summary.votes.length === 0 ? (
              <p className="text-sm text-neutral-500">No votes cast yet.</p>
            ) : (
              <ul className="space-y-2" data-testid="voter-list">
                {summary.votes.map((v) => {
                  const roleStyle =
                    ROLE_BADGE_STYLES[v.role.toLowerCase()] ?? ROLE_BADGE_STYLES.contributor;
                  const voteStyle = VOTE_BADGE_STYLES[v.vote];
                  return (
                    <li
                      key={v.user_id}
                      className="rounded border border-neutral-200 px-3 py-2 text-sm dark:border-neutral-800"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">
                            {v.display_name || v.username}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-xs font-medium ${roleStyle}`}
                          >
                            {v.role}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs text-neutral-500">
                            weight {v.weight}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-xs font-medium capitalize ${voteStyle}`}
                          >
                            {v.vote}
                          </span>
                        </div>
                      </div>
                      {v.rationale && (
                        <p className="mt-1 text-xs text-neutral-600 dark:text-neutral-400">
                          {v.rationale}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}
