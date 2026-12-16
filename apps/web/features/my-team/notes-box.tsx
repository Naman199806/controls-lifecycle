"use client";
/** The shared 1:1 notes: one field both people see. A save never overwrites a newer one (the API answers 409). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button } from "@/components/ui/primitives";
import type { Notes } from "./types";

export function NotesBox({ label, initial, save }: { label: string; initial: Notes; save: (text: string, updatedAt: string | null) => Promise<Notes> }) {
  const [text, setText] = useState(initial.notes);
  const [saved, setSaved] = useState<Notes>(initial);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true); setError(null);
    try { setSaved(await save(text, saved.updated_at)); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-2">
      <label className="block text-xs font-medium text-ink">{label}
        <textarea value={text} maxLength={8000} rows={5} onChange={(e) => setText(e.target.value)}
          className="mt-1 w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm font-normal text-ink focus:border-accent focus:outline-none" />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={busy || text === saved.notes} onClick={submit}>Save notes</Button>
        <span role="status" className="text-xs text-ink-muted">{text === saved.notes && saved.updated_at ? "Saved" : ""}</span>
      </div>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}
