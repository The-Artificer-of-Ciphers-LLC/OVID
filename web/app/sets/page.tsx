"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { searchSets, type DiscSetSearchResult } from "@/lib/api";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";

export default function SetsPage() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<DiscSetSearchResult[]>([]);
  const [searched, setSearched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await searchSets(query.trim());
      setResults(res.results);
      setSearched(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to search sets.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-bold tracking-tight mb-2">Disc Sets</h1>
      <p className="text-sm text-neutral-500 mb-6">
        Search box sets and multi-disc releases. To create a new set while submitting a disc, use the{" "}
        <Link href="/submit" className="text-blue-600 hover:underline">
          Submit
        </Link>{" "}
        page.
      </p>

      <form onSubmit={handleSearch} className="flex items-end gap-3 mb-6">
        <div className="flex-1">
          <Field id="sets-query" label="Search Sets">
            <Input
              id="sets-query"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Release title or edition name…"
              data-testid="sets-search-input"
            />
          </Field>
        </div>
        <Button type="submit" disabled={loading}>
          {loading ? "Searching…" : "Search"}
        </Button>
      </form>

      {error && <p className="text-sm text-red-600 mb-4">{error}</p>}

      {searched && results.length === 0 && (
        <p className="text-sm text-neutral-500">No disc sets found.</p>
      )}

      <div className="space-y-3">
        {results.map((s) => (
          <Link
            key={s.id}
            href={`/set/${encodeURIComponent(s.id)}`}
            className="block rounded-lg border border-neutral-200 bg-white p-4 hover:border-blue-500 dark:border-neutral-800 dark:bg-neutral-950"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold">{s.edition_name ?? "Standard Set"}</span>
              <span className="text-xs text-neutral-500">
                {s.discs.length} / {s.total_discs} discs
              </span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
