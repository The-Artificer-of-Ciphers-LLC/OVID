"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { getDisc, type TitleResponse } from "@/lib/api";
import DiscStructure from "@/components/DiscStructure";
import EpisodeMapper from "@/components/EpisodeMapper";

interface Props {
  fingerprint: string;
  submittedBy?: string | null;
}

export default function OwnerUnverifiedTitles({ fingerprint, submittedBy }: Props) {
  const { user, token } = useAuth();
  const canView = Boolean(
    user && (user.role === "admin" || (submittedBy && user.id === submittedBy)),
  );

  const [titles, setTitles] = useState<TitleResponse[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!canView) {
      setTitles(null);
      setError(null);
      return;
    }

    let cancelled = false;
    setError(null);

    getDisc(fingerprint, token)
      .then((data) => {
        if (!cancelled) {
          setTitles(data.titles);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load titles");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [canView, fingerprint, token]);

  if (!canView) {
    return (
      <p className="text-sm text-neutral-500">
        Structure withheld until a second contributor verifies this disc.
      </p>
    );
  }

  if (error) {
    return <p className="text-sm text-red-600 dark:text-red-400">{error}</p>;
  }

  if (titles === null) {
    return <p className="text-sm text-neutral-500">Loading your disc structure…</p>;
  }

  return (
    <>
      <DiscStructure titles={titles} />
      {titles.length > 0 && (
        <EpisodeMapper fingerprint={fingerprint} titles={titles} />
      )}
    </>
  );
}
