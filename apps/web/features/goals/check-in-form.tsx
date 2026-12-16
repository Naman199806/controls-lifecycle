"use client";
/** A check-in: the KPI movement is filled in; the person picks how it stands and writes why. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Field, Select } from "@/components/ui/primitives";
import { checkIn } from "./api";
import { HEALTH_LABEL } from "./logic";
import type { Health, Prefill } from "./types";

export function CheckInForm({ goalId, prefill, onSaved }: { goalId: string; prefill: Prefill; onSaved: () => void }) {
  const [health, setHealth] = useState<Health>(prefill.health);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await checkIn(goalId, health, note.trim()); setNote(""); onSaved(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={save} className="space-y-3" aria-label="Check-in">
      <p className="rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink">{prefill.text}</p>
      <Field label="How it stands">
        <Select value={health} onChange={(e) => setHealth(e.target.value as Health)}>
          {Object.entries(HEALTH_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
      </Field>
      <Field label="Why">
        <textarea className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
          rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} required />
      </Field>
      {err != null && <ErrorNotice error={err} />}
      <Button type="submit" variant="primary" disabled={busy || !note.trim()}>Save check-in</Button>
    </form>
  );
}
