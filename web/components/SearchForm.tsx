"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { lookupByUpc } from "@/lib/api";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";

function SearchFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const [query, setQuery] = useState(searchParams.get("q") ?? "");
  const [year, setYear] = useState(searchParams.get("year") ?? "");
  const [directLookup, setDirectLookup] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;

    const params = new URLSearchParams({ q: trimmed });
    if (year.trim()) params.set("year", year.trim());
    router.push(`/?${params.toString()}`);
  }

  async function handleDirectLookup(e: FormEvent) {
    e.preventDefault();
    const val = directLookup.trim();
    if (!val) return;
    setLookupError(null);

    if (/^[0-9]{8,14}$/.test(val)) {
      try {
        const res = await lookupByUpc(val);
        if (res.results.length > 0) {
          router.push(`/disc/${encodeURIComponent(res.results[0].fingerprint)}`);
          return;
        }
        setLookupError(`No disc found for UPC ${val}.`);
      } catch {
        setLookupError(`UPC lookup failed for ${val}.`);
      }
      return;
    }

    router.push(`/disc/${encodeURIComponent(val)}`);
  }

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6">
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <Field id="search-query" label="Title">
          <Input
            id="search-query"
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search for a movie or show…"
            data-testid="search-query-input"
          />
        </Field>

        <div className="flex flex-wrap items-end gap-3">
          <div className="w-28">
            <Field id="search-year" label="Year">
              <Input
                id="search-year"
                type="text"
                inputMode="numeric"
                pattern="[0-9]*"
                maxLength={4}
                value={year}
                onChange={(e) => setYear(e.target.value)}
                placeholder="e.g. 2024"
                data-testid="search-year-input"
              />
            </Field>
          </div>

          <Button type="submit" data-testid="search-submit">
            Search discs
          </Button>
        </div>
      </form>

      <form onSubmit={handleDirectLookup} className="flex flex-wrap items-end gap-3 border-t border-neutral-200 pt-4 dark:border-neutral-800">
        <div className="flex-1 min-w-[200px]">
          <Field id="direct-lookup" label="Fingerprint or UPC Lookup">
            <Input
              id="direct-lookup"
              type="text"
              value={directLookup}
              onChange={(e) => setDirectLookup(e.target.value)}
              placeholder="dvdread1-... / bd2-... / 12-digit UPC"
              data-testid="direct-lookup-input"
            />
          </Field>
        </div>
        <Button type="submit" data-testid="direct-lookup-submit">
          Go
        </Button>
        {lookupError && (
          <p className="w-full text-xs text-red-600 dark:text-red-400">{lookupError}</p>
        )}
      </form>
    </div>
  );
}

export default function SearchForm() {
  return (
    <Suspense fallback={<div className="h-12" />}>
      <SearchFormInner />
    </Suspense>
  );
}
