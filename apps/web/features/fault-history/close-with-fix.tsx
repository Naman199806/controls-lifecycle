"use client";
/**
 * Close with a fix (brief 242): when a maintenance ticket closes as fixed, three short fields (cause, what fixed it, parts,
 * and the minutes) prefilled from the ticket. It can be skipped, but a skip is counted, so a plant can see how often the
 * know-how was written down. Mount it on a ticket that is closed as fixed. Read-only toward plant systems.
 */
import { useEffect, useState } from "react";
import { Form, FormField, SaveBar, useForm } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { RepairAnswer } from "@/features/carry/repair-answer";
import { useYourName } from "@/features/machine-record/use-your-name";
import { getFix, saveFix, skipFix, type TicketMeta } from "./api";
import { FIX_SCHEMA, fixBody, fixProblem, minutesText, toValues, type FixValues } from "./logic";
import type { FaultFix } from "./types";


function Inner({ t, start, onChange }: { t: TicketMeta; start: FaultFix; onChange?: (f: FaultFix) => void }) {
  const [name, setName] = useYourName();
  const [now, setNow] = useState(start);
  const [editing, setEditing] = useState(start.answered === null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<FixValues>(`fix-${t.id}`, FIX_SCHEMA, toValues(start));
  const f = form.fieldId;

  async function run(job: () => Promise<FaultFix>) {
    setBusy(true); setError(null);
    try { const done = await job(); setNow(done); onChange?.(done); setEditing(false); form.markSaved(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const save = form.handleSubmit(async (v) => {
    const why = fixProblem(v);
    setProblem(why);
    if (why) return;
    if (!name.trim()) { setProblem("Add your name so people know who wrote this."); return; }
    await run(() => saveFix(t, fixBody(v, name.trim())));
  });

  if (!editing) {
    const mins = minutesText(now.minutes);
    return (
      <Card data-testid="close-with-fix" aria-label="Fix on record">
        <CardHeader title="Fix on record" actions={<Badge tone={now.answered === "fixed" ? "success" : "neutral"}>{now.answered === "fixed" ? "Written" : "Skipped"}</Badge>} />
        <div className="space-y-1 p-4 text-sm text-ink">
          {now.answered === "fixed" ? (
            <>
              {now.cause && <p><span className="font-medium">Cause:</span> {now.cause}</p>}
              {now.fix_text && <p><span className="font-medium">What fixed it:</span> {now.fix_text}</p>}
              <p className="text-xs text-ink-muted">{now.parts.length ? now.parts.join(", ") : "No parts"}{mins ? ` · ${mins}` : ""}</p>
              <RepairAnswer kind="ticket" id={t.id} />
            </>
          ) : <p className="text-ink-muted">Skipped. Nothing was written down for this fix.</p>}
          <Button size="sm" className="mt-2" onClick={() => setEditing(true)}>{now.answered === "fixed" ? "Edit the fix" : "Write the fix now"}</Button>
        </div>
      </Card>
    );
  }

  return (
    <Card data-testid="close-with-fix" aria-label="Close with a fix">
      <CardHeader title="What fixed it?" subtitle="Three short fields, filled in from the ticket. Next time this fault shows up, the next person sees them." />
      <div className="p-4">
        <Form onSubmit={save} summary={form.summary} summaryRef={form.summaryRef} label="Close with a fix">
          {problem && <p role="alert" className="text-sm font-medium text-danger">{problem}</p>}
          {error != null && <ErrorNotice error={error} />}
          <FormField id={f("cause")} label="Cause" error={form.errorFor("cause")} hint="What went wrong, in a few words."><Input {...form.bind("cause")} maxLength={300} /></FormField>
          <FormField id={f("fix_text")} label="What fixed it" error={form.errorFor("fix_text")}>
            <textarea {...form.bind("fix_text")} rows={3} maxLength={1000} className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-focus focus:outline-2 focus:outline-focus" />
          </FormField>
          <FormField id={f("parts")} label="Parts used" error={form.errorFor("parts")} hint="Separate parts with commas."><Input {...form.bind("parts")} /></FormField>
          <FormField id={f("minutes")} label="Minutes to fix" error={form.errorFor("minutes")}><Input {...form.bind("minutes")} inputMode="numeric" className="max-w-32" /></FormField>
          {!name && <FormField id={f("who")} label="Your name" required><Input value={name} onChange={(e) => setName(e.target.value)} /></FormField>}
          <SaveBar busy={busy} label="Save the fix">
            <Button type="button" disabled={busy} onClick={() => run(() => skipFix(t, name.trim() || "Someone"))}>Skip, this is counted</Button>
          </SaveBar>
        </Form>
      </div>
    </Card>
  );
}

export function CloseWithFix({ ticket, onChange }: { ticket: TicketMeta; onChange?: (f: FaultFix) => void }) {
  const [start, setStart] = useState<FaultFix | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { let live = true; getFix(ticket.id).then((f) => live && setStart(f), (e) => live && setError(e)); return () => { live = false; }; }, [ticket.id]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!start) return <p role="status" className="text-sm text-ink-muted">Loading the fix…</p>;
  return <Inner key={ticket.id} t={ticket} start={start} onChange={onChange} />;
}
