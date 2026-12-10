"use client";
/** Add or edit a prospect (brief 142). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { KINDS, KIND_LABEL, toBody, type ProspectDraft } from "./logic";
import type { ProspectIn } from "./types";

export const TEXTAREA = "block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40";

export function ProspectForm({ initial, title, submitLabel, onSubmit, onCancel }: {
  initial: ProspectDraft; title: string; submitLabel: string;
  onSubmit: (body: ProspectIn) => Promise<void>; onCancel: () => void;
}) {
  const [d, setD] = useState<ProspectDraft>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const set = (k: keyof ProspectDraft) => (e: { target: { value: string } }) => setD((x) => ({ ...x, [k]: e.target.value }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const got = toBody(d);
    if ("error" in got) { setProblem(got.error); return; }
    setProblem(null);
    setBusy(true);
    setError(null);
    try { await onSubmit(got.body); } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title={title} />
      <form className="space-y-3 px-4 py-3" onSubmit={submit} noValidate>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Organisation"><Input value={d.organisation} onChange={set("organisation")} maxLength={200} required /></Field>
          <Field label="Type">
            <Select value={d.kind} onChange={set("kind")}>
              {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select>
          </Field>
          <Field label="Person"><Input value={d.person_name} onChange={set("person_name")} maxLength={200} /></Field>
          <Field label="Role"><Input value={d.person_role} onChange={set("person_role")} maxLength={200} /></Field>
          <Field label="City"><Input value={d.city} onChange={set("city")} maxLength={120} /></Field>
          <Field label="State"><Input value={d.state} onChange={set("state")} maxLength={120} /></Field>
        </div>
        <Field label="Source" hint="Where the lead came from, for example an MEP intro or a conference">
          <Input value={d.source} onChange={set("source")} maxLength={200} />
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_auto]">
          <Field label="Next action"><Input value={d.next_action} onChange={set("next_action")} maxLength={300} /></Field>
          <Field label="By"><Input type="date" value={d.next_action_on} onChange={set("next_action_on")} /></Field>
        </div>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-ink">Notes (what was said; only you see these)</span>
          <textarea className={TEXTAREA} rows={3} value={d.notes} maxLength={4000} onChange={set("notes")} />
        </label>
        {problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={busy}>{submitLabel}</Button>
          <Button type="button" variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
      </form>
    </Card>
  );
}
