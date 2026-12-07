"use client";

import { useState, type FormEvent } from "react";
import { useAuth } from "@/lib/auth";
import { flagDispute, patchDisc, type DiscLookupResponse } from "@/lib/api";
import Button from "@/components/Button";
import Field from "@/components/Field";
import Input from "@/components/Input";

export default function DiscActions({ disc }: { disc: DiscLookupResponse }) {
  const { user, token } = useAuth();

  const [editOpen, setEditOpen] = useState(false);
  const [disputeOpen, setDisputeOpen] = useState(false);

  const [editionName, setEditionName] = useState(disc.edition_name ?? "");
  const [regionCode, setRegionCode] = useState(disc.region_code ?? "");
  const [upc, setUpc] = useState(disc.upc ?? "");
  const [editNote, setEditNote] = useState("");
  const [saving, setSaving] = useState(false);

  const [disputeReason, setDisputeReason] = useState("");
  const [flagging, setFlagging] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  if (!user) return null;

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setErr(null);
    setMsg(null);
    try {
      await patchDisc(
        disc.fingerprint,
        {
          edition_name: editionName.trim() || null,
          region_code: regionCode.trim() || null,
          upc: upc.trim() || null,
          edit_note: editNote.trim() || null,
        },
        token,
      );
      setMsg("Disc metadata updated.");
      setEditOpen(false);
      window.location.reload();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed to update disc.");
    } finally {
      setSaving(false);
    }
  }

  async function handleFlagDispute(e: FormEvent) {
    e.preventDefault();
    if (!disputeReason.trim()) return;
    setFlagging(true);
    setErr(null);
    setMsg(null);
    try {
      await flagDispute(disc.fingerprint, disputeReason.trim(), token);
      setMsg("Disc flagged for dispute review.");
      setDisputeOpen(false);
      window.location.reload();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed to flag dispute.");
    } finally {
      setFlagging(false);
    }
  }

  return (
    <div className="mb-8">
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          onClick={() => {
            setEditOpen((v) => !v);
            setDisputeOpen(false);
          }}
          data-testid="edit-disc-toggle"
        >
          Edit Metadata
        </Button>
        {disc.status !== "disputed" && (
          <button
            type="button"
            onClick={() => {
              setDisputeOpen((v) => !v);
              setEditOpen(false);
            }}
            className="rounded border border-amber-400 px-3 py-1.5 text-sm font-medium text-amber-700 hover:bg-amber-50 dark:border-amber-700 dark:text-amber-300 dark:hover:bg-amber-950"
            data-testid="flag-dispute-toggle"
          >
            Flag Dispute
          </button>
        )}
      </div>

      {msg && <p className="mt-2 text-sm text-green-600 dark:text-green-400">{msg}</p>}
      {err && <p className="mt-2 text-sm text-red-600 dark:text-red-400">{err}</p>}

      {editOpen && (
        <form
          onSubmit={handleSaveEdit}
          className="mt-4 space-y-3 rounded-lg border border-neutral-200 p-4 dark:border-neutral-800"
          data-testid="edit-disc-form"
        >
          <Field id="edit-edition" label="Edition Name">
            <Input
              id="edit-edition"
              value={editionName}
              onChange={(e) => setEditionName(e.target.value)}
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field id="edit-region" label="Region Code">
              <Input
                id="edit-region"
                value={regionCode}
                onChange={(e) => setRegionCode(e.target.value)}
              />
            </Field>
            <Field id="edit-upc" label="UPC">
              <Input
                id="edit-upc"
                value={upc}
                onChange={(e) => setUpc(e.target.value)}
              />
            </Field>
          </div>
          <Field id="edit-note" label="Edit Note">
            <Input
              id="edit-note"
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              placeholder="Reason for change"
            />
          </Field>
          <Button type="submit" disabled={saving} data-testid="save-disc-edit">
            {saving ? "Saving…" : "Save Changes"}
          </Button>
        </form>
      )}

      {disputeOpen && (
        <form
          onSubmit={handleFlagDispute}
          className="mt-4 space-y-3 rounded-lg border border-amber-300 p-4 dark:border-amber-800"
          data-testid="flag-dispute-form"
        >
          <Field id="dispute-reason" label="Dispute Reason">
            <Input
              id="dispute-reason"
              value={disputeReason}
              onChange={(e) => setDisputeReason(e.target.value)}
              placeholder="Describe what is incorrect on this entry"
              required
            />
          </Field>
          <Button type="submit" disabled={flagging} data-testid="submit-dispute-flag">
            {flagging ? "Submitting…" : "Submit Dispute"}
          </Button>
        </form>
      )}
    </div>
  );
}
