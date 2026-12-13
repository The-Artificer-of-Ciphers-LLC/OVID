"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { getSet, patchSet, type DiscSetSearchResult } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";

export default function SetDetailPage() {
  const params = useParams<{ id: string }>();
  const setId = params?.id ?? "";
  const { user, token } = useAuth();

  const [setObj, setSetObj] = useState<DiscSetSearchResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editEdition, setEditEdition] = useState("");
  const [editTotalDiscs, setEditTotalDiscs] = useState(1);
  const [savingDetails, setSavingDetails] = useState(false);
  const [detailsNotice, setDetailsNotice] = useState<string | null>(null);

  const [linkFp, setLinkFp] = useState("");
  const [linkDiscNum, setLinkDiscNum] = useState(1);
  const [saving, setSaving] = useState(false);

  async function refresh() {
    if (!setId) return;
    setLoading(true);
    try {
      const data = await getSet(setId);
      setSetObj(data);
      setEditEdition(data.edition_name ?? "");
      setEditTotalDiscs(data.total_discs);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load set.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [setId]);

  async function handleSaveDetails(e: FormEvent) {
    e.preventDefault();
    if (!setId) return;
    setSavingDetails(true);
    setError(null);
    setDetailsNotice(null);
    try {
      const updated = await patchSet(
        setId,
        {
          edition_name: editEdition.trim() || null,
          total_discs: editTotalDiscs,
        },
        token,
      );
      setSetObj(updated);
      setEditEdition(updated.edition_name ?? "");
      setEditTotalDiscs(updated.total_discs);
      setDetailsNotice("Set details saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save set details.");
    } finally {
      setSavingDetails(false);
    }
  }

  async function handleLinkDisc(e: FormEvent) {
    e.preventDefault();
    if (!linkFp.trim() || !setId) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await patchSet(
        setId,
        { add_disc_fingerprint: linkFp.trim(), disc_number: linkDiscNum },
        token,
      );
      setSetObj(updated);
      setLinkFp("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to link disc.");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <div className="mx-auto max-w-3xl px-4 py-12 text-sm text-neutral-400">Loading…</div>;
  }

  if (!setObj) {
    return <div className="mx-auto max-w-3xl px-4 py-12 text-sm text-red-600">{error ?? "Set not found."}</div>;
  }

  const minTotalDiscs = Math.max(1, ...setObj.discs.map((d) => d.disc_number));
  const isDoubleSided =
    setObj.discs.some((d) => d.disc_side === 1) &&
    setObj.discs.some((d) => d.disc_side === 2);
  const heading = setObj.release_title
    ? `${setObj.release_title}${setObj.release_year ? ` (${setObj.release_year})` : ""}`
    : (setObj.edition_name ?? "Disc Set");

  const formatSide = (side?: number | null) =>
    side === 1 ? "Side A" : side === 2 ? "Side B" : null;
  const formatAspect = (aspect?: string | null) =>
    aspect === "16:9"
      ? "Widescreen (16:9)"
      : aspect === "4:3"
        ? "Full Screen (4:3)"
        : null;

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <div className="flex flex-wrap items-center gap-2 mb-1">
        <h1 className="text-2xl font-bold tracking-tight">{heading}</h1>
        {isDoubleSided && (
          <span className="rounded bg-purple-100 px-2 py-0.5 text-xs font-medium text-purple-800 dark:bg-purple-900 dark:text-purple-200">
            Double-sided
          </span>
        )}
      </div>
      {setObj.release_title && setObj.edition_name && (
        <p className="text-sm font-medium text-neutral-600 dark:text-neutral-300 mb-1">
          {setObj.edition_name}
        </p>
      )}
      <p className="text-sm text-neutral-500 mb-6">
        {setObj.discs.length} of {setObj.total_discs} discs linked
      </p>

      {error && <p className="text-sm text-red-600 mb-4">{error}</p>}
      {detailsNotice && <p className="text-sm text-green-600 dark:text-green-400 mb-4">{detailsNotice}</p>}

      <section className="mb-8">
        <h2 className="text-lg font-semibold mb-3">Member Discs</h2>
        {setObj.discs.length === 0 ? (
          <p className="text-sm text-neutral-500">No discs linked to this set yet.</p>
        ) : (
          <ul className="space-y-2">
            {setObj.discs.map((d) => {
              const sideLabel = formatSide(d.disc_side);
              const aspectLabel = formatAspect(d.aspect_ratio);
              return (
                <li
                  key={d.fingerprint}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border border-neutral-200 p-3 text-sm dark:border-neutral-800"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/disc/${encodeURIComponent(d.fingerprint)}`}
                      className="font-mono text-blue-600 hover:underline"
                    >
                      Disc {d.disc_number}: {d.fingerprint}
                    </Link>
                    {sideLabel && (
                      <span className="rounded bg-neutral-100 px-2 py-0.5 text-xs font-medium text-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
                        {sideLabel}
                      </span>
                    )}
                    {d.disc_label && (
                      <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900 dark:text-amber-200">
                        {d.disc_label}
                      </span>
                    )}
                    {aspectLabel && (
                      <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                        {aspectLabel}
                      </span>
                    )}
                    {d.season_number != null && (
                      <span className="rounded bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-800 dark:bg-indigo-900 dark:text-indigo-200">
                        Season {d.season_number}
                      </span>
                    )}
                    {d.episode_range && (
                      <span className="rounded bg-teal-100 px-2 py-0.5 text-xs font-mono font-medium text-teal-800 dark:bg-teal-900 dark:text-teal-200">
                        {d.episode_range}
                      </span>
                    )}
                    {d.edition_name && d.edition_name !== setObj.edition_name && (
                      <span className="text-xs text-neutral-500">
                        {d.edition_name}
                      </span>
                    )}
                  </div>
                  <span className="text-xs text-neutral-500">{d.format}</span>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {user && (
        <div className="space-y-6">
          <form
            onSubmit={handleSaveDetails}
            className="space-y-3 rounded-lg border border-neutral-200 p-4 dark:border-neutral-800"
          >
            <h2 className="text-sm font-semibold">Edit Set Details</h2>
            <Field id="edit-edition" label="Edition Name">
              <Input
                id="edit-edition"
                value={editEdition}
                onChange={(e) => setEditEdition(e.target.value)}
                placeholder="e.g. Collector's Edition"
              />
            </Field>
            <Field id="edit-total-discs" label="Total Discs">
              <Input
                id="edit-total-discs"
                type="number"
                min={minTotalDiscs}
                value={editTotalDiscs}
                onChange={(e) => setEditTotalDiscs(Number(e.target.value))}
                required
              />
            </Field>
            <Button type="submit" disabled={savingDetails}>
              {savingDetails ? "Saving…" : "Save Set Details"}
            </Button>
          </form>

          <form
            onSubmit={handleLinkDisc}
            className="space-y-3 rounded-lg border border-neutral-200 p-4 dark:border-neutral-800"
          >
            <h2 className="text-sm font-semibold">Link Existing Disc</h2>
            <Field id="link-fp" label="Disc Fingerprint">
              <Input
                id="link-fp"
                value={linkFp}
                onChange={(e) => setLinkFp(e.target.value)}
                placeholder="dvdread1-... or bd2-..."
                required
              />
            </Field>
            <Field id="link-num" label="Disc Number">
              <Input
                id="link-num"
                type="number"
                min={1}
                max={setObj.total_discs}
                value={linkDiscNum}
                onChange={(e) => setLinkDiscNum(Number(e.target.value))}
              />
            </Field>
            <Button type="submit" disabled={saving}>
              {saving ? "Linking…" : "Link Disc"}
            </Button>
          </form>
        </div>
      )}
    </div>
  );
}
