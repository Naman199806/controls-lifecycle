"use client";
/** Line › Changes › Request (brief 125): why, which machines, the risk check (PFMEA rows with their RPN) and the
 *  rollback plan. Sending it for approval routes it by a fixed rule (rules.moc_routing); the server says who. */
import { useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createMoc, fmeaOptions, lineMachines } from "./api";
import { KINDS, KIND_LABEL, emptyForm, rpnLabel, validateForm } from "./logic";
import { MocFrame, myName } from "./shared";
import type { MocForm } from "./types";

const enc = encodeURIComponent;
const Textarea = (p: React.ComponentProps<"textarea">) => (
  <textarea {...p} className="min-h-[96px] w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" />
);

function toggle(list: string[], id: string): string[] {
  return list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
}

function FormBody({ lineId }: { lineId: string }) {
  const router = useRouter();
  const [f, setF] = useState<MocForm>(() => emptyForm(myName()));
  const [errors, setErrors] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const machines = useLoad(() => lineMachines(lineId), [lineId]);
  const rows = useLoad(() => fmeaOptions(lineId, f.machine_ids), [lineId, f.machine_ids.join(",")]);
  const set = <K extends keyof MocForm>(k: K, v: MocForm[K]) => setF((x) => ({ ...x, [k]: v }));

  const send = async (submit: boolean) => {
    const next = { ...f, submit };
    const problems = validateForm(next);
    setErrors(problems);
    if (problems.length) return;
    setBusy(true); setErr(null);
    try {
      const m = await createMoc(lineId, next);
      router.push(`/lines/${enc(lineId)}/changes/${enc(m.id)}`);
    } catch (e) { setErr(e); setBusy(false); }
  };

  return (
    <form className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]" onSubmit={(e) => { e.preventDefault(); void send(true); }} noValidate>
      <div className="space-y-4">
        <Card className="space-y-3 px-4 py-3" aria-label="The change">
          <h2 className="text-sm font-semibold text-ink">The change</h2>
          <Field label="Kind of change">
            <Select aria-label="Kind of change" value={f.kind} onChange={(e) => set("kind", e.target.value as MocForm["kind"])}>
              {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select>
          </Field>
          <Field label="Title"><Input aria-label="Title" value={f.title} onChange={(e) => set("title", e.target.value)} placeholder="Shorten the jam timer on the capper" /></Field>
          <Field label="Why is it needed?"><Textarea aria-label="Why is it needed?" value={f.reason} onChange={(e) => set("reason", e.target.value)} /></Field>
          <Field label="Your name" hint="Signed on the request">
            <Input aria-label="Your name" value={f.your_name} onChange={(e) => set("your_name", e.target.value)} />
          </Field>
        </Card>
        <Card className="space-y-3 px-4 py-3" aria-label="Risk check">
          <h2 className="text-sm font-semibold text-ink">Risk check</h2>
          <Field label="What could go wrong?"><Textarea aria-label="Risk notes" value={f.risk_notes} onChange={(e) => set("risk_notes", e.target.value)} /></Field>
          <label className="flex min-h-[44px] items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={f.safety} onChange={(e) => set("safety", e.target.checked)} className="size-4" />
            This touches safety (lockout, guarding, interlocks, e-stops, light curtains)
          </label>
          <fieldset>
            <legend className="mb-1 text-sm font-medium text-ink">PFMEA rows this change touches</legend>
            {!rows.data ? <SkeletonRows rows={2} /> : rows.data.length === 0 ? (
              <p className="text-sm text-ink-muted">{f.machine_ids.length ? "No PFMEA rows for these machines." : "Pick the machines first to see their PFMEA rows."}</p>
            ) : (
              <ul className="divide-y divide-line rounded-md border border-line">
                {rows.data.map((r) => (
                  <li key={r.id}>
                    <label className="flex min-h-[48px] cursor-pointer items-start gap-3 px-3 py-2">
                      <input type="checkbox" className="mt-1 size-4" checked={f.fmea_row_ids.includes(r.id)}
                        onChange={() => set("fmea_row_ids", toggle(f.fmea_row_ids, r.id))} />
                      <span className="text-sm text-ink">
                        {r.item}: {r.failure_mode}
                        <span className="block text-xs text-ink-muted">{r.fmea_title} · {rpnLabel(r.rpn, r.ap)}</span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
          <Field label="Rollback plan" hint="How you get back if it goes wrong. Required to send for approval.">
            <Textarea aria-label="Rollback plan" value={f.rollback_plan} onChange={(e) => set("rollback_plan", e.target.value)} />
          </Field>
        </Card>
      </div>
      <div className="space-y-4">
        <Card className="space-y-2 px-4 py-3" aria-label="Affected machines">
          <CardHeader title="Affected machines" subtitle="At least one" />
          {!machines.data ? <SkeletonRows rows={2} /> : (
            <ul>
              {machines.data.map((m) => (
                <li key={m.id}>
                  <label className="flex min-h-[44px] cursor-pointer items-center gap-3 px-1 text-sm text-ink">
                    <input type="checkbox" className="size-4" checked={f.machine_ids.includes(m.id)}
                      onChange={() => set("machine_ids", toggle(f.machine_ids, m.id))} />
                    {m.name}
                  </label>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="space-y-3 px-4 py-3" aria-label="Send">
          <p className="text-sm text-ink-muted">
            The line owner (or the backup covering) approves every change. Safety-related changes also need a safety reviewer; PLC
            changes also need a controls engineer. You never approve your own request.
          </p>
          {errors.length > 0 && (
            <ul role="alert" className="list-disc rounded-md bg-danger-soft px-6 py-2 text-sm text-danger">
              {errors.map((e) => <li key={e}>{e}</li>)}
            </ul>
          )}
          {err != null && <ErrorNotice error={err} />}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" disabled={busy}>Send for approval</Button>
            <Button type="button" disabled={busy} onClick={() => void send(false)}>Save draft</Button>
            <Badge tone="info">Read-only toward the plant</Badge>
          </div>
        </Card>
      </div>
    </form>
  );
}

export default function NewMocPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={6} />}>
      <MocFrame title="Request a change" crumbs={[{ label: "Request" }]}
        description="Say what changes, why, what could go wrong and how you would roll it back.">
        {(lineId) => <FormBody lineId={lineId} />}
      </MocFrame>
    </Suspense>
  );
}
