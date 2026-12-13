"use client";

import { useState } from "react";
import type { TitleResponse } from "@/lib/api";
import ChapterList from "./ChapterList";

const TITLE_TYPE_LABELS: Record<string, string> = {
  extra: "Extra",
  documentary: "Documentary",
  featurette: "Featurette",
  commentary: "Commentary",
  deleted_scenes: "Deleted Scenes",
  interview: "Interview",
  behind_the_scenes: "Behind the Scenes",
  trailer: "Trailer",
  menu: "Menu",
  special: "Special",
  combined_episode: "Combined",
  play_all: "Play All",
  main_feature: "Main Feature",
  episode: "Episode",
};

export function formatTitleType(titleType: string): string {
  const mapped = TITLE_TYPE_LABELS[titleType];
  if (mapped) return mapped;
  return titleType
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function formatEpisodeCode(
  seasonNumber: number | null | undefined,
  episodeNumber: number | null | undefined,
  episodeEndNumber?: number | null,
): string | null {
  if (seasonNumber == null || episodeNumber == null) return null;
  const s = String(seasonNumber).padStart(2, "0");
  const e = String(episodeNumber).padStart(2, "0");
  if (episodeEndNumber != null && episodeEndNumber > episodeNumber) {
    const eEnd = String(episodeEndNumber).padStart(2, "0");
    return `S${s}E${e}\u2013E${eEnd}`;
  }
  return `S${s}E${e}`;
}

function formatDuration(secs: number | null): string {
  if (secs == null) return "—";
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = Math.floor(secs % 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function summarizeTracks(
  tracks: { language: string | null; codec: string | null; channels: number | null }[],
): string {
  if (tracks.length === 0) return "—";
  return tracks
    .map((t) => {
      const lang = t.language?.toUpperCase() ?? "??";
      const codec = t.codec ?? "";
      const ch = t.channels != null ? `${t.channels}ch` : "";
      return [lang, codec, ch].filter(Boolean).join(" ");
    })
    .join(", ");
}

export default function DiscStructure({ titles }: { titles: TitleResponse[] }) {
  const [showUnmapped, setShowUnmapped] = useState(true);

  if (titles.length === 0) {
    return <p className="text-sm text-neutral-500">No title structure available.</p>;
  }

  const isMapped = (t: TitleResponse) =>
    t.season_number != null && t.episode_number != null;
  const isLabeled = (t: TitleResponse) =>
    Boolean(t.title_type || t.display_name);
  const mappedCount = titles.filter(isMapped).length;
  const unmappedCount = titles.length - mappedCount;
  const visibleTitles = showUnmapped ? titles : titles.filter(isMapped);

  return (
    <div>
      {mappedCount > 0 && unmappedCount > 0 && (
        <div className="mb-2 flex items-center justify-end">
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-neutral-600 dark:text-neutral-400">
            <input
              type="checkbox"
              checked={showUnmapped}
              onChange={(e) => setShowUnmapped(e.target.checked)}
              data-testid="toggle-unmapped-titles"
              aria-label="Show unmapped titles"
              className="rounded border-neutral-300 text-blue-600 focus:ring-blue-500 dark:border-neutral-700"
            />
            <span>Show unmapped titles ({unmappedCount})</span>
          </label>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-neutral-200 text-left text-xs text-neutral-500 dark:border-neutral-800">
              <th className="py-2 pr-3">#</th>
              <th className="py-2 pr-3">Title</th>
              <th className="py-2 pr-3">Duration</th>
              <th className="py-2 pr-3">Chapters</th>
              <th className="py-2 pr-3">Audio</th>
              <th className="py-2">Subtitles</th>
            </tr>
          </thead>
          <tbody>
            {visibleTitles.map((title) => {
              const mapped = isMapped(title);
              const labeled = isLabeled(title);
              const episodeCode = formatEpisodeCode(
                title.season_number,
                title.episode_number,
                title.episode_end_number,
              );
              const showTypeBadge =
                Boolean(title.title_type) &&
                !(title.title_type === "main_feature" && title.is_main_feature) &&
                !(title.title_type === "episode" && episodeCode);
              return (
                <tr
                  key={title.title_index}
                  className={`border-b border-neutral-100 dark:border-neutral-800/50 ${
                    mappedCount > 0 && !mapped && !labeled ? "opacity-60" : ""
                  }`}
                  data-testid="title-row"
                >
                  <td className="py-2 pr-3 tabular-nums">{title.title_index}</td>
                  <td className="py-2 pr-3 font-medium">
                    {title.display_name ?? `Title ${title.title_index}`}
                    {title.is_main_feature && (
                      <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800 dark:bg-amber-900 dark:text-amber-200">
                        Main
                      </span>
                    )}
                    {episodeCode && (
                      <span
                        className="ml-2 rounded bg-indigo-100 px-1.5 py-0.5 text-xs font-mono font-medium text-indigo-800 dark:bg-indigo-900 dark:text-indigo-200"
                        data-testid={`episode-badge-${title.title_index}`}
                      >
                        {episodeCode}
                      </span>
                    )}
                    {showTypeBadge && title.title_type && (
                      <span
                        className="ml-2 rounded bg-teal-100 px-1.5 py-0.5 text-xs text-teal-800 dark:bg-teal-900 dark:text-teal-200"
                        data-testid={`title-type-badge-${title.title_index}`}
                      >
                        {formatTitleType(title.title_type)}
                      </span>
                    )}
                    {mappedCount > 0 && !mapped && !labeled && (
                      <span className="ml-2 rounded bg-neutral-100 px-1.5 py-0.5 text-xs text-neutral-500 dark:bg-neutral-800 dark:text-neutral-400">
                        Unmapped
                      </span>
                    )}
                    {title.episode_name && (
                      <span className="ml-2 text-xs text-neutral-600 dark:text-neutral-300">
                        {title.episode_name}
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 tabular-nums">{formatDuration(title.duration_secs)}</td>
                  <td className="py-2 pr-3 tabular-nums">
                    {title.chapters && title.chapters.length > 0 ? (
                      <ChapterList chapters={title.chapters} titleIndex={title.title_index} />
                    ) : (
                      <>{title.chapter_count ?? "\u2014"}</>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-xs">{summarizeTracks(title.audio_tracks)}</td>
                  <td className="py-2 text-xs">{summarizeTracks(title.subtitle_tracks)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
