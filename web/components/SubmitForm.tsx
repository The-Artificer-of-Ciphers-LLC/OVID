"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { submitDisc, ApiError, type DiscSubmitRequest, type TitleCreate, type ChapterCreate, type DiscSetSearchResult } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";
import SetSearchInput from "@/components/SetSearchInput";
import ChapterEditor from "@/components/ChapterEditor";

// ---------------------------------------------------------------------------
// Types for the fingerprint JSON emitted by `ovid fingerprint --json`
// ---------------------------------------------------------------------------

interface FingerprintJson {
  fingerprint: string;
  fingerprint_aliases?: string[];
  format: string;
  disc_label?: string | null;
  region_code?: string | null;
  titles?: { title_index?: number; chapters?: ChapterCreate[] }[];
  structure?: {
    titles?: unknown[];
    playlists?: unknown[];
  };
}

function getSourceTitles(data: FingerprintJson | null): { title_index?: number; chapters?: ChapterCreate[] }[] {
  if (!data) return [];
  if (Array.isArray(data.titles) && data.titles.length > 0) return data.titles;
  if (Array.isArray(data.structure?.titles) && data.structure.titles.length > 0) {
    return data.structure.titles as { title_index?: number; chapters?: ChapterCreate[] }[];
  }
  if (Array.isArray(data.structure?.playlists)) {
    return data.structure.playlists as { title_index?: number; chapters?: ChapterCreate[] }[];
  }
  return [];
}

function parseTitleCount(data: FingerprintJson): number {
  return getSourceTitles(data).length;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function SubmitForm() {
  const router = useRouter();
  const { user, token } = useAuth();

  // Parsed fingerprint data
  const [fpData, setFpData] = useState<FingerprintJson | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);

  // Form fields
  const [editionName, setEditionName] = useState("");
  const [discNumber, setDiscNumber] = useState(1);
  const [totalDiscs, setTotalDiscs] = useState(1);
  const [releaseTitle, setReleaseTitle] = useState("");
  const [releaseYear, setReleaseYear] = useState<number | "">("");
  const [contentType, setContentType] = useState("movie");
  const [regionCode, setRegionCode] = useState("");
  const [upc, setUpc] = useState("");
  const [discLabel, setDiscLabel] = useState("");
  const [tmdbId, setTmdbId] = useState<number | "">("");
  const [imdbId, setImdbId] = useState("");

  // Set state
  const [isPartOfSet, setIsPartOfSet] = useState(false);
  const [selectedSetId, setSelectedSetId] = useState<string | null>(null);
  const [selectedSetInfo, setSelectedSetInfo] = useState<DiscSetSearchResult | null>(null);
  const [isCreatingNewSet, setIsCreatingNewSet] = useState(false);

  // Chapter state
  const [titleChapters, setTitleChapters] = useState<Record<number, ChapterCreate[]>>({});

  // Submission state
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null);

  // -----------------------------------------------------------------------
  // File handler
  // -----------------------------------------------------------------------

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    setParseError(null);
    setSubmitError(null);
    setSubmitSuccess(null);
    setFpData(null);
    setTitleChapters({});

    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = () => {
      try {
        const json = JSON.parse(reader.result as string);
        if (!json.fingerprint || !json.format) {
          setParseError(
            "Invalid fingerprint file: missing 'fingerprint' or 'format' field. Use 'ovid fingerprint --json' to generate a valid file.",
          );
          return;
        }
        const parsed = json as FingerprintJson;
        setFpData(parsed);
        if (parsed.disc_label) setDiscLabel(parsed.disc_label);
        if (parsed.region_code) setRegionCode(parsed.region_code);
        const initChapters: Record<number, ChapterCreate[]> = {};
        getSourceTitles(parsed).forEach((t, i) => {
          const tIdx = t.title_index ?? i + 1;
          if (Array.isArray(t.chapters) && t.chapters.length > 0) {
            initChapters[tIdx] = t.chapters;
          }
        });
        setTitleChapters(initChapters);
      } catch {
        setParseError("Failed to parse JSON. Ensure the file is valid JSON.");
      }
    };
    reader.onerror = () => setParseError("Failed to read the file.");
    reader.readAsText(file);
  }

  // -----------------------------------------------------------------------
  // Submit handler
  // -----------------------------------------------------------------------

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!fpData || !user) return;

    const trimmedTitle = releaseTitle.trim();
    if (!trimmedTitle) {
      setSubmitError("Release title is required.");
      return;
    }

    setSubmitting(true);
    setSubmitError(null);

    const payload: DiscSubmitRequest = {
      fingerprint: fpData.fingerprint,
      format: fpData.format,
      region_code: regionCode.trim() || undefined,
      upc: upc.trim() || undefined,
      disc_label: discLabel.trim() || undefined,
      edition_name: editionName.trim() || undefined,
      disc_number: discNumber,
      total_discs: totalDiscs,
      disc_set_id: selectedSetId ?? undefined,
      release: {
        title: trimmedTitle,
        year: releaseYear === "" ? null : releaseYear,
        content_type: contentType,
        tmdb_id: tmdbId === "" ? undefined : tmdbId,
        imdb_id: imdbId.trim() || undefined,
      },
      titles: getSourceTitles(fpData).map((t, i) => {
        const tIdx = t.title_index ?? i + 1;
        const chs = titleChapters[tIdx] || [];
        return {
          ...t,
          title_index: tIdx,
          chapters: chs.map((ch) => ({
            chapter_index: ch.chapter_index,
            name: ch.name,
            start_time_secs: ch.start_time_secs,
          })),
        };
      }) as TitleCreate[],
    };

    try {
      const result = await submitDisc(payload, token);
      setSubmitSuccess(result.message ?? "Disc submitted successfully.");
      // Redirect to disc detail page after a short delay so the user sees the success message
      setTimeout(() => {
        router.push(`/disc/${encodeURIComponent(fpData.fingerprint)}`);
      }, 1200);
    } catch (err) {
      if (err instanceof ApiError) {
        setSubmitError(`${err.message} (${err.code})`);
      } else {
        setSubmitError("An unexpected error occurred.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  // -----------------------------------------------------------------------
  // Shared select class (D-02 token/D-03 focus-visible parity; Input primitive
  // only wraps <input>, so <select> mirrors its classes directly)
  // -----------------------------------------------------------------------

  const EDITION_SUGGESTIONS = [
    "Extended Edition", "Director's Cut", "Theatrical",
    "Criterion Collection", "Special Edition", "Ultimate Edition",
  ];

  const selectClass =
    "w-full rounded border border-neutral-300 bg-white px-3 py-2 text-sm outline-none " +
    "focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-neutral-950 " +
    "dark:border-neutral-700 dark:bg-neutral-900";

  // -----------------------------------------------------------------------
  // Render
  // -----------------------------------------------------------------------

  return (
    <div>
      {/* File input */}
      <div className="mb-6">
        <Field id="fp-file" label="Fingerprint JSON file">
          <Input
            id="fp-file"
            type="file"
            accept=".json"
            onChange={handleFileChange}
            data-testid="fp-file-input"
            className="text-sm text-neutral-500 file:mr-3 file:rounded file:border-0 file:bg-blue-600 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-white hover:file:bg-blue-700 file:cursor-pointer file:transition-colors"
          />
        </Field>
        <p className="mt-1 text-sm text-neutral-500">
          Generate with: <code>ovid fingerprint /dev/disc0 --json &gt; disc.json</code>
        </p>
      </div>

      {parseError && (
        <div
          data-testid="parse-error"
          aria-live="polite"
          className="mb-4 rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300"
        >
          {parseError}
        </div>
      )}

      {/* Preview + form */}
      {fpData && (
        <form onSubmit={handleSubmit}>
          {/* Preview card */}
          <div
            data-testid="fp-preview"
            className="mb-6 rounded border border-neutral-200 bg-neutral-50 p-4 text-sm dark:border-neutral-800 dark:bg-neutral-900"
          >
            <h3 className="font-semibold mb-2">Fingerprint Preview</h3>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-neutral-500">Fingerprint</dt>
              <dd className="font-mono text-sm break-all">{fpData.fingerprint}</dd>
              <dt className="text-neutral-500">Format</dt>
              <dd>{fpData.format}</dd>
              <dt className="text-neutral-500">Titles</dt>
              <dd>{parseTitleCount(fpData)}</dd>
            </dl>
          </div>

          {/* Release metadata fields */}
          <fieldset className="mb-6 space-y-4">
            <legend className="text-sm font-semibold mb-2">Release Details</legend>

            <Field id="release-title" label="Release Title *">
              <Input
                id="release-title"
                type="text"
                required
                value={releaseTitle}
                onChange={(e) => setReleaseTitle(e.target.value)}
                placeholder="e.g. Blade Runner 2049"
              />
            </Field>

            <div className="flex gap-4">
              <div className="flex-1">
                <Field id="release-year" label="Year">
                  <Input
                    id="release-year"
                    type="number"
                    min={1900}
                    max={2099}
                    value={releaseYear}
                    onChange={(e) =>
                      setReleaseYear(e.target.value === "" ? "" : Number(e.target.value))
                    }
                    placeholder="e.g. 2017"
                  />
                </Field>
              </div>
              <div className="flex-1">
                <Field id="content-type" label="Content Type">
                  <select
                    id="content-type"
                    value={contentType}
                    onChange={(e) => setContentType(e.target.value)}
                    className={selectClass}
                  >
                    <option value="movie">Movie</option>
                    <option value="tv_show">TV Show</option>
                  </select>
                </Field>
              </div>
            </div>
          </fieldset>

          {/* Disc metadata fields */}
          <fieldset className="mb-6 space-y-4">
            <legend className="text-sm font-semibold mb-2">Disc Details</legend>

            <Field id="edition-name" label="Edition Name">
              <Input
                id="edition-name"
                type="text"
                value={editionName}
                onChange={(e) => setEditionName(e.target.value)}
                placeholder="e.g. Director's Cut, Criterion Collection"
              />
            </Field>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Field id="region-code" label="Region Code">
                <Input
                  id="region-code"
                  type="text"
                  value={regionCode}
                  onChange={(e) => setRegionCode(e.target.value)}
                  placeholder="e.g. A, 1, FREE"
                />
              </Field>
              <Field id="upc" label="UPC Barcode">
                <Input
                  id="upc"
                  type="text"
                  value={upc}
                  onChange={(e) => setUpc(e.target.value)}
                  placeholder="e.g. 012345678905"
                />
              </Field>
              <Field id="disc-label" label="Disc Label">
                <Input
                  id="disc-label"
                  type="text"
                  value={discLabel}
                  onChange={(e) => setDiscLabel(e.target.value)}
                  placeholder="From disc / bdmt"
                />
              </Field>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Field id="tmdb-id" label="TMDB ID (optional)">
                <Input
                  id="tmdb-id"
                  type="number"
                  value={tmdbId}
                  onChange={(e) => setTmdbId(e.target.value ? Number(e.target.value) : "")}
                  placeholder="e.g. 603"
                />
              </Field>
              <Field id="imdb-id" label="IMDb ID (optional)">
                <Input
                  id="imdb-id"
                  type="text"
                  value={imdbId}
                  onChange={(e) => setImdbId(e.target.value)}
                  placeholder="e.g. tt0133093"
                />
              </Field>
            </div>
          </fieldset>

          {/* Set toggle */}
          <div className="mb-6">
            <label className="relative inline-flex items-center cursor-pointer gap-2">
              <input
                type="checkbox"
                className="sr-only peer"
                checked={isPartOfSet}
                onChange={(e) => {
                  setIsPartOfSet(e.target.checked);
                  if (!e.target.checked) {
                    setSelectedSetId(null);
                    setSelectedSetInfo(null);
                    setIsCreatingNewSet(false);
                    setDiscNumber(1);
                    setTotalDiscs(1);
                  }
                }}
                data-testid="set-toggle"
              />
              <div className="w-9 h-5 bg-neutral-200 peer-focus-visible:ring-2 peer-focus-visible:ring-blue-500 peer-focus-visible:ring-offset-2 dark:peer-focus-visible:ring-offset-neutral-950 rounded-full peer peer-checked:bg-blue-600 after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:after:translate-x-full dark:bg-neutral-700" />
              <span className="text-sm font-normal">Part of a multi-disc set?</span>
            </label>
          </div>

          {isPartOfSet && (
            <fieldset className="mb-6 space-y-4 transition-all duration-200" data-testid="set-fields">
              <legend className="text-sm font-semibold mb-2">Set Details</legend>

              {!isCreatingNewSet && !selectedSetInfo && (
                <SetSearchInput
                  onSelect={(setId, setInfo) => {
                    setSelectedSetId(setId);
                    setSelectedSetInfo(setInfo);
                  }}
                  onCreateNew={() => setIsCreatingNewSet(true)}
                />
              )}

              {selectedSetInfo && (
                <div className="rounded border border-neutral-200 bg-neutral-50 p-3 text-sm dark:border-neutral-800 dark:bg-neutral-900">
                  Selected: {selectedSetInfo.edition_name ?? "Unnamed set"} ({selectedSetInfo.discs.length}/{selectedSetInfo.total_discs} discs)
                  <button
                    type="button"
                    className="ml-2 rounded text-blue-600 text-sm outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-neutral-950"
                    onClick={() => { setSelectedSetId(null); setSelectedSetInfo(null); }}
                  >
                    Change
                  </button>
                </div>
              )}

              {isCreatingNewSet && (
                <Field id="set-edition-name" label="Edition Name">
                  <Input
                    id="set-edition-name"
                    type="text"
                    list="edition-suggestions"
                    value={editionName}
                    onChange={(e) => setEditionName(e.target.value)}
                    placeholder="e.g. Extended Edition"
                    data-testid="set-edition-name"
                  />
                  <datalist id="edition-suggestions">
                    {EDITION_SUGGESTIONS.map(s => <option key={s} value={s} />)}
                  </datalist>
                </Field>
              )}

              <div className="flex gap-4">
                <div className="flex-1">
                  <Field id="disc-number" label="Disc Number">
                    <Input id="disc-number" type="number" min={1} value={discNumber} onChange={(e) => setDiscNumber(Number(e.target.value))} />
                  </Field>
                </div>
                <div className="flex-1">
                  <Field id="total-discs" label="Total Discs">
                    <Input id="total-discs" type="number" min={1} value={totalDiscs} onChange={(e) => setTotalDiscs(Number(e.target.value))} />
                  </Field>
                </div>
              </div>
            </fieldset>
          )}

          {/* Chapter editors per title */}
          {getSourceTitles(fpData).length > 0 && (
            <fieldset className="mb-6 space-y-4">
              <legend className="text-sm font-semibold mb-2">Chapters</legend>
              {getSourceTitles(fpData).map((title, i) => {
                const tIdx = title.title_index ?? i + 1;
                return (
                  <div key={tIdx} className="mb-4">
                    <div className="text-sm font-medium mb-1">Title {tIdx}</div>
                    <ChapterEditor
                      titleIndex={tIdx}
                      chapters={titleChapters[tIdx] || []}
                      onChange={(chapters) => setTitleChapters(prev => ({...prev, [tIdx]: chapters}))}
                    />
                  </div>
                );
              })}
            </fieldset>
          )}

          {/* Error / success messages */}
          {submitError && (
            <div
              data-testid="submit-error"
              aria-live="polite"
              className="mb-4 rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300"
            >
              {submitError}
            </div>
          )}
          {submitSuccess && (
            <div
              data-testid="submit-success"
              aria-live="polite"
              className="mb-4 rounded border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-700 dark:border-green-800 dark:bg-green-950 dark:text-green-300"
            >
              {submitSuccess}
            </div>
          )}

          {/* Submit button */}
          <Button type="submit" disabled={submitting}>
            {submitting ? "Submitting…" : "Submit disc"}
          </Button>
        </form>
      )}
    </div>
  );
}
