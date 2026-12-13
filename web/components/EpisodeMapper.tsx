"use client";

import { useState, type FormEvent } from "react";
import { useAuth } from "@/lib/auth";
import {
  patchDiscTitles,
  type DiscLookupResponse,
  type TitleEpisodePatch,
  type TitleResponse,
} from "@/lib/api";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";

interface EpisodeRowState {
  title_index: number;
  display_name: string;
  initial_display_name: string;
  duration_secs: number | null;
  title_type: string;
  season_number: string;
  episode_number: string;
  episode_end_number: string;
  episode_name: string;
}

type EpisodeFilter = "all" | "mapped" | "unmapped";

const TITLE_TYPES = [
  "episode",
  "combined_episode",
  "play_all",
  "main_feature",
  "extra",
  "documentary",
  "featurette",
  "commentary",
  "deleted_scenes",
  "interview",
  "behind_the_scenes",
  "trailer",
  "menu",
  "special",
];

function formatDuration(secs: number | null): string {
  if (secs == null) return "—";
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = Math.floor(secs % 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function isRowMapped(row: EpisodeRowState): boolean {
  return row.season_number.trim() !== "" && row.episode_number.trim() !== "";
}

function toRowStates(titles: TitleResponse[]): EpisodeRowState[] {
  return titles.map((t) => ({
    title_index: t.title_index,
    display_name: t.display_name ?? "",
    initial_display_name: t.display_name ?? "",
    duration_secs: t.duration_secs ?? null,
    title_type: t.title_type ?? "",
    season_number: t.season_number != null ? String(t.season_number) : "",
    episode_number: t.episode_number != null ? String(t.episode_number) : "",
    episode_end_number: t.episode_end_number != null ? String(t.episode_end_number) : "",
    episode_name: t.episode_name ?? "",
  }));
}

function parseOptionalInt(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isInteger(parsed) ? parsed : NaN;
}

export default function EpisodeMapper({
  fingerprint,
  titles,
  onSaved,
}: {
  fingerprint: string;
  titles: TitleResponse[];
  onSaved?: (updated: DiscLookupResponse) => void;
}) {
  const { user, token } = useAuth();

  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<EpisodeRowState[]>(() => toRowStates(titles));
  const [filter, setFilter] = useState<EpisodeFilter>("all");
  const [editNote, setEditNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  if (!user || titles.length === 0) return null;

  const mappedCount = rows.filter(isRowMapped).length;
  const unmappedCount = rows.length - mappedCount;
  const visibleRows = rows.filter((row) => {
    if (filter === "mapped") return isRowMapped(row);
    if (filter === "unmapped") return !isRowMapped(row);
    return true;
  });

  function updateRow(
    titleIndex: number,
    field: keyof Omit<EpisodeRowState, "title_index" | "initial_display_name" | "duration_secs">,
    value: string,
  ) {
    setRows((prev) =>
      prev.map((row) =>
        row.title_index === titleIndex ? { ...row, [field]: value } : row,
      ),
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    const payload: TitleEpisodePatch[] = [];
    for (const row of rows) {
      const season = parseOptionalInt(row.season_number);
      const episode = parseOptionalInt(row.episode_number);
      const episodeEnd = parseOptionalInt(row.episode_end_number);

      if (Number.isNaN(season) || (season != null && season < 0)) {
        setError(`Title ${row.title_index}: season number must be 0 or greater.`);
        return;
      }
      if (Number.isNaN(episode) || (episode != null && episode < 1)) {
        setError(`Title ${row.title_index}: episode number must be 1 or greater.`);
        return;
      }
      if (Number.isNaN(episodeEnd) || (episodeEnd != null && episodeEnd < 1)) {
        setError(`Title ${row.title_index}: end episode must be 1 or greater.`);
        return;
      }
      if (episode != null && season == null) {
        setError(`Title ${row.title_index}: season number is required when episode number is set.`);
        return;
      }
      if (episodeEnd != null) {
        if (episode == null) {
          setError(`Title ${row.title_index}: episode number is required when end episode is set.`);
          return;
        }
        if (episodeEnd < episode) {
          setError(`Title ${row.title_index}: end episode must be >= episode number.`);
          return;
        }
      }

      const patchItem: TitleEpisodePatch = {
        title_index: row.title_index,
        title_type: row.title_type.trim() || null,
        season_number: season,
        episode_number: episode,
        episode_end_number: episodeEnd,
        episode_name: row.episode_name.trim() || null,
      };
      if (row.display_name.trim() !== row.initial_display_name.trim()) {
        patchItem.display_name = row.display_name.trim() || null;
      }
      payload.push(patchItem);
    }

    setSaving(true);
    try {
      const updated = await patchDiscTitles(
        fingerprint,
        {
          titles: payload,
          edit_note: editNote.trim() || null,
        },
        token,
      );
      if (updated.titles) {
        setRows(toRowStates(updated.titles));
      }
      setEditNote("");
      setSuccess("Episode mappings saved.");
      setOpen(false);
      onSaved?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save episode mappings.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-4">
      <Button
        type="button"
        variant="ghost"
        onClick={() => {
          setOpen((v) => !v);
          setError(null);
        }}
        data-testid="episode-mapper-toggle"
      >
        {open ? "Close Episode Mapper" : "Edit Episode Mappings"}
      </Button>

      {success && (
        <p className="mt-2 text-sm text-green-600 dark:text-green-400" data-testid="episode-mapper-success">
          {success}
        </p>
      )}
      {error && (
        <p className="mt-2 text-sm text-red-600 dark:text-red-400" data-testid="episode-mapper-error">
          {error}
        </p>
      )}

      {open && (
        <form
          onSubmit={handleSubmit}
          className="mt-4 space-y-4 rounded-lg border border-neutral-200 p-4 dark:border-neutral-800"
          data-testid="episode-mapper-form"
        >
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                { key: "all", label: `All (${rows.length})`, testId: "episode-filter-all" },
                { key: "mapped", label: `Mapped (${mappedCount})`, testId: "episode-filter-mapped" },
                { key: "unmapped", label: `Unmapped (${unmappedCount})`, testId: "episode-filter-unmapped" },
              ] as const
            ).map((btn) => (
              <button
                key={btn.key}
                type="button"
                onClick={() => setFilter(btn.key)}
                data-testid={btn.testId}
                aria-pressed={filter === btn.key}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                  filter === btn.key
                    ? "bg-blue-600 text-white"
                    : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
                }`}
              >
                {btn.label}
              </button>
            ))}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-neutral-200 text-left text-xs text-neutral-500 dark:border-neutral-800">
                  <th className="py-2 pr-2">#</th>
                  <th className="py-2 pr-2">Display Name</th>
                  <th className="py-2 pr-2">Duration</th>
                  <th className="py-2 pr-2">Type</th>
                  <th className="py-2 pr-2">Season</th>
                  <th className="py-2 pr-2">Episode</th>
                  <th className="py-2 pr-2">End Ep</th>
                  <th className="py-2">Episode Name</th>
                </tr>
              </thead>
              <tbody>
                {visibleRows.length === 0 ? (
                  <tr>
                    <td
                      colSpan={8}
                      className="py-4 text-center text-sm text-neutral-500 dark:text-neutral-400"
                    >
                      No {filter === "mapped" ? "mapped" : "unmapped"} titles.
                    </td>
                  </tr>
                ) : (
                  visibleRows.map((row) => {
                    const typeOptions =
                      row.title_type && !TITLE_TYPES.includes(row.title_type)
                        ? [row.title_type, ...TITLE_TYPES]
                        : TITLE_TYPES;
                    return (
                      <tr
                        key={row.title_index}
                        className="border-b border-neutral-100 dark:border-neutral-800/50"
                        data-testid={`episode-mapper-row-${row.title_index}`}
                      >
                        <td className="py-2 pr-2 font-medium whitespace-nowrap">
                          {`Title ${row.title_index}`}
                        </td>
                        <td className="py-2 pr-2 min-w-44">
                          <Input
                            type="text"
                            maxLength={200}
                            aria-label={`Display name for title ${row.title_index}`}
                            value={row.display_name}
                            onChange={(e) =>
                              updateRow(row.title_index, "display_name", e.target.value)
                            }
                            placeholder={`Title ${row.title_index} (extra / custom name)`}
                          />
                        </td>
                        <td className="py-2 pr-2 tabular-nums whitespace-nowrap text-neutral-600 dark:text-neutral-400">
                          {formatDuration(row.duration_secs)}
                        </td>
                        <td className="py-2 pr-2">
                        <select
                          aria-label={`Title type for title ${row.title_index}`}
                          value={row.title_type}
                          onChange={(e) => updateRow(row.title_index, "title_type", e.target.value)}
                          className="rounded border border-neutral-300 bg-white px-2 py-1.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-900"
                        >
                          <option value="">—</option>
                          {typeOptions.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="py-2 pr-2 w-20">
                        <Input
                          type="number"
                          min={0}
                          aria-label={`Season for title ${row.title_index}`}
                          value={row.season_number}
                          onChange={(e) => updateRow(row.title_index, "season_number", e.target.value)}
                          placeholder="0+"
                        />
                      </td>
                      <td className="py-2 pr-2 w-20">
                        <Input
                          type="number"
                          min={1}
                          aria-label={`Episode for title ${row.title_index}`}
                          value={row.episode_number}
                          onChange={(e) => updateRow(row.title_index, "episode_number", e.target.value)}
                          placeholder="1+"
                        />
                      </td>
                      <td className="py-2 pr-2 w-20">
                        <Input
                          type="number"
                          min={1}
                          aria-label={`End episode for title ${row.title_index}`}
                          value={row.episode_end_number}
                          onChange={(e) =>
                            updateRow(row.title_index, "episode_end_number", e.target.value)
                          }
                          placeholder="—"
                        />
                      </td>
                        <td className="py-2 min-w-[180px]">
                          <Input
                            type="text"
                            maxLength={200}
                            aria-label={`Episode name for title ${row.title_index}`}
                            value={row.episode_name}
                            onChange={(e) => updateRow(row.title_index, "episode_name", e.target.value)}
                            placeholder="Optional episode title"
                          />
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <Field id="episode-edit-note" label="Edit Note">
            <Input
              id="episode-edit-note"
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              placeholder="Optional note explaining episode mapping changes"
            />
          </Field>

          <Button type="submit" disabled={saving}>
            {saving ? "Saving…" : "Save Episode Mappings"}
          </Button>
        </form>
      )}
    </div>
  );
}
