"use client";
/** Maintenance by usage on a machine (brief 217): PM plans due every N run hours, cycles, parts or days (whichever
 *  comes first), the forecast, and the meters behind them. The rules run on the API; this shows them. */
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { myName, setMyName } from "@/features/line-book/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { addReading, createSuggestedTicket, createUsagePlan, getMeters, getWarnPct, listUsagePlans, retireUsagePlan, setWarnPct } from "./api";
import { byUrgency, criterionText, KIND_LABEL, planBody, STATE_LABEL, STATE_TONE, type PlanForm } from "./logic";
import type { Meter, UsagePlan } from "./types";
import { Needs } from "@/features/write-access/needs";

type Machine = { id: string; name: string; line_id: string };

export function UsagePanel({ machine, plantId }: { machine: Machine; plantId: string }) {
  const data = useLoad(async () => {
    const [plans, meters, warnPct] = await Promise.all([listUsagePlans(machine.id), getMeters(machine.id), getWarnPct(plantId)]);
    return { plans, meters, warnPct };
  }, [machine.id, plantId]);
  const [failed, setFailed] = useState<unknown>(null);
  const run = async (action: () => Promise<void>) => {
    try { setFailed(null); await action(); data.reload(); return true; } catch (e) { setFailed(e); return false; }
  };
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={4} label="Loading usage maintenance" />;
  const { plans, meters, warnPct } = data.data;
  return (
    <Card aria-label="Maintenance by usage" data-usage-panel>
      <CardHeader title="Maintenance by usage" subtitle="Due by run hours, cycles, parts or days, whichever comes first. A due plan opens one PM ticket; closing it starts the count again." />
      <div className="space-y-4 p-4">
        {failed != null && <ErrorNotice error={failed} />}
        {plans.length === 0 ? <p className="text-sm text-ink-muted">No usage plan on this machine yet.</p> : (
          <ul className="space-y-3" aria-label="Usage PM plans">
            {byUrgency(plans).map((p) => <Plan key={p.id} p={p}
              onRetire={() => run(() => retireUsagePlan(p.id))}
              onTicket={() => run(() => createSuggestedTicket(p.id, myName() || "Someone"))} />)}
          </ul>
        )}
        <Needs action="plant_settings.maintenance" block><NewPlan onCreate={(body) => run(() => createUsagePlan(machine, body))} /></Needs>
        <Meters meters={meters} onReading={(kind, body) => run(() => addReading(machine.id, kind, body))} />
        <Needs action="plant_settings.maintenance" block><WarnSetting pct={warnPct} onSave={(n) => run(() => setWarnPct(plantId, n))} /></Needs>
      </div>
    </Card>
  );
}

function Plan({ p, onRetire, onTicket }: { p: UsagePlan; onRetire: () => void; onTicket: () => void }) {
  return (
    <li className="rounded-md border border-line p-3" data-usage-plan={p.title}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATE_TONE[p.state]}>{STATE_LABEL[p.state]}</Badge>
        <span className="text-sm font-medium text-ink">{p.title}</span>
        <span className="ml-auto text-sm text-ink-muted" data-forecast>{p.forecast}</span>
      </div>
      <ul className="mt-2 space-y-1.5">
        {p.criteria.map((c) => (
          <li key={c.kind} className="text-xs text-ink-muted">
            <span className="tabular-nums">{criterionText(c)}</span>
            <progress className="mt-0.5 block h-1.5 w-full" max={100} value={Math.min(100, c.pct)} aria-label={`${p.title}: ${criterionText(c)}`} />
          </li>
        ))}
      </ul>
      {p.check_this.length > 0 && (
        <p className="mt-2 text-xs text-ink" data-check-this><Badge tone="accent">Check this</Badge> {p.check_this.join("; ")}</p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {p.ticket_id && <Link className="text-sm text-accent-strong underline" href={`/tickets/${p.ticket_id}`}>PM ticket #{p.ticket_number}</Link>}
        {p.suggest_ticket && <>
          <span className="text-xs text-ink-muted">Not created by itself while the meter is flagged.</span>
          <Button size="sm" onClick={onTicket}>Create PM ticket</Button>
        </>}
        <Needs action="plant_settings.maintenance" hide><Button size="sm" variant="ghost" className="ml-auto" onClick={onRetire} aria-label={`Retire ${p.title}`}>Retire</Button></Needs>
      </div>
    </li>
  );
}

const EMPTY: Omit<PlanForm, "name"> = { title: "", run_hours: "", cycles: "", parts: "", days: "", last_done: "" };

function NewPlan({ onCreate }: { onCreate: (body: Exclude<ReturnType<typeof planBody>, string>) => Promise<boolean> }) {
  const [f, setF] = useState(EMPTY);
  const [name, setName] = useState(() => myName());
  const [problem, setProblem] = useState("");
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const body = planBody({ ...f, name });
    if (typeof body === "string") { setProblem(body); return; }
    setProblem("");
    setMyName(name);
    if (await onCreate(body)) setF(EMPTY);
  };
  return (
    <details className="rounded-md border border-line p-3">
      <summary className="cursor-pointer text-sm font-medium text-ink">New usage plan</summary>
      <form className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={submit} noValidate>
        <div className="sm:col-span-2 lg:col-span-4"><Field label="Title"><Input value={f.title} onChange={set("title")} maxLength={160} /></Field></div>
        <Field label="Every run hours"><Input inputMode="numeric" value={f.run_hours} onChange={set("run_hours")} /></Field>
        <Field label="Every cycles"><Input inputMode="numeric" value={f.cycles} onChange={set("cycles")} /></Field>
        <Field label="Every parts"><Input inputMode="numeric" value={f.parts} onChange={set("parts")} /></Field>
        <Field label="Every days"><Input inputMode="numeric" value={f.days} onChange={set("days")} /></Field>
        <Field label="Last done" hint="Empty: today"><Input type="date" value={f.last_done} onChange={set("last_done")} /></Field>
        <Field label="Your name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} /></Field>
        <div className="flex items-end"><Button type="submit" variant="primary">Add plan</Button></div>
        {problem && <p role="alert" className="text-sm text-danger sm:col-span-2 lg:col-span-4">{problem}</p>}
      </form>
    </details>
  );
}

function Meters({ meters, onReading }: { meters: Meter[]; onReading: (k: Meter["kind"], b: { reading: number; reset: boolean; your_name: string }) => Promise<boolean> }) {
  return (
    <section aria-label="Usage meters">
      <h3 className="text-sm font-semibold text-ink">Meters</h3>
      <ul className="mt-2 grid gap-3 md:grid-cols-3">
        {meters.map((m) => (
          <li key={m.kind} className="rounded-md border border-line p-3" data-meter={m.kind}>
            <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">{KIND_LABEL[m.kind]}
              <Badge tone={m.source === "signal" ? "info" : "neutral"}>{m.source === "signal" ? "From signal" : "Entered by hand"}</Badge>
              {m.check_reason && <Badge tone="accent">Check this</Badge>}
            </p>
            <p className="mt-1 text-xs text-ink-muted tabular-nums">
              {m.total.toLocaleString("en-US")} counted{m.per_day != null ? ` · about ${m.per_day.toLocaleString("en-US")} a day` : ""}
            </p>
            {m.check_reason && <p className="mt-1 text-xs text-ink-muted">{m.check_reason}</p>}
            {m.source === "manual" && <ReadingForm meter={m} onSave={(b) => onReading(m.kind, b)} />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function ReadingForm({ meter, onSave }: { meter: Meter; onSave: (b: { reading: number; reset: boolean; your_name: string }) => Promise<boolean> }) {
  const [value, setValue] = useState("");
  const [reset, setReset] = useState(false);
  const [problem, setProblem] = useState("");
  const last = meter.readings[0];
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const reading = Number(value);
    if (value.trim() === "" || !Number.isFinite(reading) || reading < 0) { setProblem("Type the number on the meter, 0 or more."); return; }
    setProblem("");
    if (await onSave({ reading, reset, your_name: myName() || "Someone" })) { setValue(""); setReset(false); }
  };
  return (
    <form className="mt-2 space-y-2" onSubmit={submit}>
      <Field label={`${KIND_LABEL[meter.kind]} reading`} hint={last ? `Last: ${last.reading.toLocaleString("en-US")} on ${last.day} by ${last.by_name}` : "The number on the machine's meter today"}>
        <Input inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
      </Field>
      <label className="flex items-center gap-2 text-xs text-ink-muted"><input type="checkbox" checked={reset} onChange={(e) => setReset(e.target.checked)} /> Meter was zeroed or replaced</label>
      <Button size="sm" type="submit">Save reading</Button>
      {problem && <p role="alert" className="text-xs text-danger">{problem}</p>}
    </form>
  );
}

function WarnSetting({ pct, onSave }: { pct: number; onSave: (n: number) => Promise<boolean> }) {
  const [value, setValue] = useState(String(pct));
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const n = Number(value);
    if (!Number.isInteger(n) || n < 1 || n > 100) { setSaid({ ok: false, text: "Type a whole number from 1 to 100." }); return; }
    setSaid(null);
    if (await onSave(n)) setSaid({ ok: true, text: API_CONFIGURED ? `Saved: the plant warns at ${n}%.` : "Sample data: the warning level is not saved." });
  };
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={submit} noValidate>
      <div className="w-56"><Field label="Warn at percent (whole plant)"><Input inputMode="numeric" value={value} onChange={(e) => setValue(e.target.value)} /></Field></div>
      <Button size="sm" type="submit">Save warning level</Button>
      {said && <p role={said.ok ? "status" : "alert"} className={said.ok ? "text-xs text-ink-muted" : "text-xs text-danger"}>{said.text}</p>}
    </form>
  );
}
