// SiblingDiscs -- horizontal card row showing sibling discs in a multi-disc set.

import Link from "next/link";
import type { SiblingDiscSummary } from "@/lib/api";

// ---------------------------------------------------------------------------
// Format badge colors (per UI-SPEC)
// ---------------------------------------------------------------------------

const FORMAT_COLORS: Record<string, string> = {
  dvd: "bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200",
  "blu-ray": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  uhd: "bg-violet-100 text-violet-800 dark:bg-violet-900 dark:text-violet-200",
};

// ---------------------------------------------------------------------------
// Duration formatter
// ---------------------------------------------------------------------------

function _formatDuration(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return `${h}h ${m}m`;
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface SiblingDiscsProps {
  editionName: string | null;
  discNumber: number;
  totalDiscs: number;
  siblings: SiblingDiscSummary[];
  currentFingerprint: string;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function SiblingDiscs({
  editionName,
  discNumber,
  totalDiscs,
  siblings,
  // currentFingerprint is part of the prop contract (passed by callers/tests)
  // but the current disc slot is identified via discNumber below, so it is
  // intentionally not destructured here.
}: SiblingDiscsProps) {
  // Build a map of disc_number -> sibling for quick lookup
  const siblingByNumber = new Map<number, SiblingDiscSummary>();
  for (const s of siblings) {
    siblingByNumber.set(s.disc_number, s);
  }

  // Build all slot numbers from 1 to totalDiscs
  const slots = Array.from({ length: totalDiscs }, (_, i) => i + 1);

  const heading = editionName
    ? `Part of: ${editionName} (Disc ${discNumber} of ${totalDiscs})`
    : `Part of a ${totalDiscs}-disc set (Disc ${discNumber} of ${totalDiscs})`;

  return (
    <section className="mb-8" data-testid="sibling-discs">
      <h2 className="text-sm font-bold mb-3">{heading}</h2>
      <div className="flex flex-wrap gap-4">
        {slots.map((slotNum) => {
          // Current disc slot — the API excludes the current disc from siblings,
          // so check by slot number before falling through to the empty check.
          if (slotNum === discNumber) {
            return (
              <div
                key={slotNum}
                className="rounded-lg border border-blue-500 bg-blue-50 p-4 min-w-[180px] max-w-[220px] dark:border-blue-400 dark:bg-blue-950"
                aria-current="true"
                data-testid="sibling-card-current"
              >
                <div className="flex items-center justify-between mb-1">
                  <span className="text-sm font-normal text-neutral-500">Disc {slotNum}</span>
                  <span className="text-sm rounded px-2 py-1 bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                    Current
                  </span>
                </div>
                <p className="text-sm font-bold truncate">This disc</p>
              </div>
            );
          }

          const sibling = siblingByNumber.get(slotNum);

          // Empty slot -- disc not yet submitted
          if (!sibling) {
            return (
              <div
                key={slotNum}
                className="rounded-lg border border-dashed border-neutral-300 bg-transparent p-4 min-w-[180px] max-w-[220px] dark:border-neutral-700"
                aria-disabled="true"
                data-testid={`sibling-card-empty-${slotNum}`}
              >
                <p className="text-sm font-normal text-neutral-400">Disc {slotNum}</p>
                <p className="text-sm text-neutral-400 mt-1">Not yet submitted</p>
              </div>
            );
          }

          const formatKey = sibling.format.toLowerCase();
          const badgeColor =
            FORMAT_COLORS[formatKey] ??
            "bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300";

          return (
            <Link
              key={slotNum}
              href={`/disc/${sibling.fingerprint}`}
              aria-label={`View Disc ${sibling.disc_number}: ${sibling.main_title ?? "Untitled"}`}
              className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 min-w-[180px] max-w-[220px] outline-none hover:border-neutral-300 hover:shadow-sm transition-all focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 dark:border-neutral-800 dark:bg-neutral-900 dark:focus-visible:ring-offset-neutral-950"
              data-testid={`sibling-card-${sibling.disc_number}`}
            >
              <div className="flex items-center justify-between mb-1">
                <span className="text-sm font-normal text-neutral-500">Disc {sibling.disc_number}</span>
                <span className={`text-sm rounded px-2 py-1 ${badgeColor}`}>
                  {sibling.format}
                </span>
              </div>
              <p className="text-sm font-bold truncate">{sibling.main_title ?? "Untitled"}</p>
              {(sibling.disc_side != null || sibling.disc_label || sibling.aspect_ratio) && (
                <p className="text-xs text-neutral-500 truncate mt-0.5">
                  {[
                    sibling.disc_side === 1 ? "Side A" : sibling.disc_side === 2 ? "Side B" : null,
                    sibling.disc_label,
                    sibling.aspect_ratio === "16:9"
                      ? "Widescreen (16:9)"
                      : sibling.aspect_ratio === "4:3"
                        ? "Full Screen (4:3)"
                        : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              )}
              {sibling.duration_secs != null && (
                <p className="text-sm text-neutral-400">{_formatDuration(sibling.duration_secs)}</p>
              )}
              {sibling.track_count != null && (
                <p className="text-sm text-neutral-400">{sibling.track_count} tracks</p>
              )}
            </Link>
          );
        })}
      </div>
    </section>
  );
}
