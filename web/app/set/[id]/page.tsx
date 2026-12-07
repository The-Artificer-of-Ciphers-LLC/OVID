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

  const [linkFp, setLinkFp] = useState("");
  const [linkDiscNum, setLinkDiscNum] = useState(1);
  const [saving, setSaving] = useState(false);

  async function refresh() {
    if (!setId) return;
    setLoading(true);
    try {
      const data = await getSet(setId);
      setSetObj(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load set.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [setId]);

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

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-bold tracking-tight mb-1">
        {setObj.edition_name ?? "Disc Set"}
      </h1>
      <p className="text-sm text-neutral-500 mb-6">
        {setObj.discs.length} of {setObj.total_discs} discs linked
      </p>

      {error && <p className="text-sm text-red-600 mb-4">{error}</p>}

      <section className="mb-8">
        <h2 className="text-lg font-semibold mb-3">Member Discs</h2>
        {setObj.discs.length === 0 ? (
          <p className="text-sm text-neutral-500">No discs linked to this set yet.</p>
        ) : (
          <ul className="space-y-2">
            {setObj.discs.map((d) => (
              <li
                key={d.fingerprint}
                className="flex items-center justify-between rounded border border-neutral-200 p-3 text-sm dark:border-neutral-800"
              >
                <Link
                  href={`/disc/${encodeURIComponent(d.fingerprint)}`}
                  className="font-mono text-blue-600 hover:underline"
                >
                  Disc {d.disc_number}: {d.fingerprint}
                </Link>
                <span className="text-xs text-neutral-500">{d.format}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {user && (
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
      )}
    </div>
  );
}
