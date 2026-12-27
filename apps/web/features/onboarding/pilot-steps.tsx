"use client";
/** The five /onboard steps (brief 107). Numbers come from the API (rules.line_health); nothing here computes a
 *  verdict. The headline is one of the rules' fixed sentences, never written by an AI. */
import { PartChip } from "@/components/parts/part-chip";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Stat, StatusPill, Table, Td, Th,
} from "@/components/ui/primitives";
import type { Machine } from "@/lib/types";
import { download, healthPath, pilotPdfPath, uploadCardFile } from "./pilot-api";
import { changeLabel, hours, isCount, missingLabel, money, parseCost, progress, rowsLabel, suggestedResults } from "./pilot-logic";
import { HowWeGotThis, ImpactTiles } from "@/features/impact/how-we-got-this";
import type { Card as CardT, LineHealth, Onboarding, PilotIn, ResultIn, ReviewQueue, Tracker } from "./pilot-types";

/* ---------- 1. Name the line and its cost of downtime ---------- */
export function LineStep({ o, defaultSource, onSave }: { o: Onboarding; defaultSource: string;
  onSave: (body: PilotIn) => Promise<void> }) {
  const p = o.pilot;
  const [cost, setCost] = useState(String(p?.cost_per_hour ?? o.cost_per_hour));
  const [source, setSource] = useState(p?.cost_source ?? (o.cost_is_default ? defaultSource : o.cost_source));
  const [goals, setGoals] = useState((p?.goals ?? ["Find every discontinued part with no spare",
    "Cut repeat faults on the line"]).join("\n"));
  const [start, setStart] = useState(p?.start_date ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const value = parseCost(cost);
  const submit = async () => {
    if (value == null || !source.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await onSave({ cost_per_hour: value, cost_source: source.trim(), start_date: start || undefined,
        goals: goals.split("\n").map((g) => g.trim()).filter(Boolean).slice(0, 10) });
    } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader title={`1. ${o.line}: cost of downtime`} subtitle={`${o.plant} · ${o.machines} machine${o.machines === 1 ? "" : "s"}`}
        actions={p ? <Badge tone="success">Pilot started {p.start_date}</Badge> : <Badge>Not started</Badge>} />
      <div className="grid gap-4 p-4 md:grid-cols-2">
        <Field label="Cost of downtime per hour (USD)" hint={o.cost_is_default && !p ? `Default ${money(o.cost_per_hour)} an hour (a benchmark). Edit it to your plant's figure.` : undefined}>
          <Input inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} aria-invalid={value == null}
            aria-describedby="cost-source-note" />
        </Field>
        <Field label="Where this figure comes from">
          <Input value={source} maxLength={500} onChange={(e) => setSource(e.target.value)} />
        </Field>
        <Field label="Goals agreed up front" hint="One per line. These go on the pilot report.">
          <textarea className="min-h-24 w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            value={goals} onChange={(e) => setGoals(e.target.value)} />
        </Field>
        <Field label="Pilot start date" hint="The baseline is the 90 days before it. Empty means today.">
          <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <p id="cost-source-note" className="text-xs text-ink-muted md:col-span-2">
          Every cost in the report is hours lost x {value != null ? money(value) : "this figure"} an hour, and shows this source.
        </p>
        {error != null && <div className="md:col-span-2"><ErrorNotice error={error} /></div>}
        <div className="md:col-span-2">
          <Button variant="primary" disabled={busy || value == null || !source.trim()} onClick={submit}>
            {p ? "Save line details" : "Start the pilot"}
          </Button>
        </div>
      </div>
    </Card>
  );
}

/* ---------- 2. Drop files ---------- */
function FileCard({ c, o, machines, onDone }: { c: CardT; o: Onboarding; machines: Machine[]; onDone: () => void }) {
  const [machineId, setMachineId] = useState("");
  const [state, setState] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const needsMachine = c.key === "plc" || c.key === "robot_hmi" || c.key === "manuals";
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setState("uploading");
    try {
      await uploadCardFile(c.key, { lineId: o.line_id, plantId: o.plant_id, machineId: machineId || null }, file, setState);
      setState("done");
      onDone();
    } catch (e) { setError(e); setState(null); }
  };
  const id = `file-${c.key}`;
  return (
    <Card className="flex flex-col">
      <div className="flex items-start justify-between gap-2 border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink">{c.label}</h3>
        {c.done ? <Badge tone="success">Done</Badge> : <Badge>Not yet</Badge>}
      </div>
      <div className="flex flex-1 flex-col gap-2 p-4 text-sm">
        <p className="text-ink-muted">{c.reads}</p>
        <p className="text-xs text-ink-faint">{c.never_writes}</p>
        <p className="text-xs text-ink">{c.detail}</p>
        {needsMachine && (
          <Field label="Machine">
            <Select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              <option value="">{c.key === "manuals" ? "Pick a machine" : "New machine (file name)"}</option>
              {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          </Field>
        )}
        <div className="mt-auto pt-2">
          <label htmlFor={id} className="inline-flex h-10 cursor-pointer items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken focus-within:ring-2 focus-within:ring-accent md:h-9">
            Upload file
            <input id={id} type="file" className="sr-only" accept={c.accepts.split(" ").join(",")}
              disabled={state === "uploading" || (c.key === "manuals" && !machineId)}
              onChange={(e) => upload(e.target.files?.[0])} />
          </label>
          <span className="ml-2 text-xs text-ink-muted" aria-live="polite">
            {state === "uploading" ? "Reading the file" : state && state !== "done" ? state : state === "done" ? "Read" : c.accepts}
          </span>
        </div>
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}

export function FilesStep({ o, machines, onChange }: { o: Onboarding; machines: Machine[]; onChange: () => void }) {
  const pr = progress(o.cards);
  return (
    <section aria-labelledby="files-h" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="files-h" className="text-sm font-semibold text-ink">2. Drop files</h2>
        <p className="text-xs text-ink-muted">{pr.label}. Every card is optional; the report says what is missing.</p>
      </div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {o.cards.map((c) => <FileCard key={c.key} c={c} o={o} machines={machines} onDone={onChange} />)}
      </div>
    </section>
  );
}

/* ---------- 3. Review queue ---------- */
export function ReviewStep({ q }: { q: ReviewQueue | null }) {
  return (
    <Card>
      <CardHeader title="3. Review queue" subtitle="Matches that need a person, biggest downtime impact first" />
      {!q ? <p className="p-4 text-sm text-ink-muted">Loading the queue</p>
        : q.items.length === 0
          ? <div className="p-4"><EmptyState title="Nothing to review" body="Every machine in the work orders matched and no proposal is waiting." /></div>
          : (
            <ul className="divide-y divide-line">
              {q.items.map((i) => (
                <li key={`${i.kind}-${i.ref}`} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-ink"><Badge tone={i.kind === "machine" ? "info" : "neutral"}>{i.kind === "machine" ? "Machine" : "Part"}</Badge>{" "}{i.label}</p>
                    <p className="text-xs text-ink-muted">{i.detail}</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-xs tabular-nums text-ink-muted">{hours(i.impact_hours)} h · {money(i.impact_cost)}</span>
                    <Link href={i.target === "work_orders" ? "/work-orders/import" : "/review"}
                      className="text-sm font-medium text-accent-strong underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                      {i.target === "work_orders" ? "Match machine" : "Review"}
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
    </Card>
  );
}

/* ---------- 4. Line health report ---------- */
export function ReportStep({ h, o }: { h: LineHealth; o: Onboarding }) {
  const [error, setError] = useState<unknown>(null);
  const get = (fmt: "pdf" | "xlsx") => download(healthPath(h.line_id, fmt), fmt === "pdf" ? h.pdf_filename : h.xlsx_filename).catch(setError);
  const f = h.faults;
  return (
    <Card>
      <CardHeader title="4. Line health report" subtitle={`${h.as_of} · cost of downtime ${money(h.cost_per_hour)} an hour (${h.cost_source})`}
        actions={<><Button size="sm" onClick={() => get("pdf")}>Download PDF</Button><Button size="sm" onClick={() => get("xlsx")}>Download Excel</Button></>} />
      <div className="space-y-4 p-4">
        <p className="text-lg font-semibold leading-snug text-ink">{h.headline.text}</p>
        <p className="text-xs text-ink-muted">Fixed sentence from the rules, filled with the numbers below. Missing inputs: {missingLabel({ cards: o.cards, missing: h.missing })}.</p>
        {error != null && <ErrorNotice error={error} />}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Discontinued / End of Life" value={h.obsolete.installed} hint={`${h.obsolete.unknown} not researched yet`} />
          <Stat label="With no spare" value={h.obsolete.spares_checked ? h.obsolete.no_spare : "Not checked"} tone="danger" hint="No usable spare on the shelf" />
          <Stat label={`Repeat faults (${f.window_days} days)`} value={f.rows.length} hint={`${hours(f.total_hours)} hours lost`} />
          <Stat label="Cost of repeat faults" value={money(f.total_cost)} tone="danger" hint={`at ${money(h.cost_per_hour)} an hour`} />
        </div>

        <h3 className="text-sm font-semibold text-ink">Discontinued and end-of-life parts installed</h3>
        {h.obsolete.rows.length === 0 ? <p className="text-sm text-ink-muted">None found in the files provided.</p> : (
          <Table>
            <thead><tr><Th>Status</Th><Th>Catalog no.</Th><Th className="hidden md:table-cell">Machine / device</Th><Th>Spares</Th><Th className="hidden lg:table-cell">Lifecycle source</Th></tr></thead>
            <tbody>
              {h.obsolete.rows.map((r) => (
                <tr key={r.device_id}>
                  <Td><StatusPill status={r.lifecycle_status} /></Td>
                  <Td><PartChip catalog={r.catalog_number} /><span className="block text-xs text-ink-muted md:hidden">{r.machine} / {r.device_name}</span></Td>
                  <Td className="hidden md:table-cell">{r.machine} / {r.device_name}</Td>
                  <Td>{r.spares_on_shelf == null ? "Not checked" : r.spares_on_shelf === 0 ? <Badge tone="danger">No spare</Badge> : `${r.spares_on_shelf} on shelf`}</Td>
                  <Td className="hidden break-all text-xs text-ink-muted lg:table-cell">{r.lifecycle_source ?? "Not researched"}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}

        <h3 className="text-sm font-semibold text-ink">Repeat faults, {f.since} to {f.until}</h3>
        {f.rows.length === 0 ? <p className="text-sm text-ink-muted">No repeat faults in the work orders provided.</p> : (
          <Table>
            <thead><tr><Th>Machine</Th><Th>Fault</Th><Th className="hidden md:table-cell">Times</Th><Th className="hidden md:table-cell">Hours</Th><Th>Cost</Th><Th className="hidden lg:table-cell">Rows</Th></tr></thead>
            <tbody>
              {f.rows.map((r) => (
                <tr key={`${r.machine}-${r.fault}`}>
                  <Td>{r.machine}<span className="block text-xs text-ink-muted md:hidden">{r.occurrences} times · {hours(r.hours_lost)} h</span></Td>
                  <Td><span className="font-mono text-sm">{r.fault}</span></Td>
                  <Td className="hidden tabular-nums md:table-cell">{r.occurrences}</Td>
                  <Td className="hidden tabular-nums md:table-cell">{hours(r.hours_lost)}</Td>
                  <Td className="tabular-nums">{money(r.cost)}</Td>
                  <Td className="hidden text-xs text-ink-muted lg:table-cell">{rowsLabel(r.evidence, h.labels)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <h3 className="mb-2 text-sm font-semibold text-ink">PM gaps</h3>
            {h.pm_gaps.length === 0 ? <p className="text-sm text-ink-muted">Every machine with failures has a PM plan.</p> : (
              <ul className="space-y-1 text-sm">{h.pm_gaps.map((g) => <li key={g.machine_id}>{g.machine}: {g.failures} failures, {hours(g.hours_lost)} h, no PM plan</li>)}</ul>
            )}
          </div>
          <div>
            <h3 className="mb-2 text-sm font-semibold text-ink">Knowledge gaps</h3>
            {h.knowledge_gaps.length === 0 ? <p className="text-sm text-ink-muted">Every machine has a manual and fault codes.</p> : (
              <ul className="space-y-1 text-sm">{h.knowledge_gaps.map((g) => <li key={g.machine_id}>{g.machine}: no {g.missing.map((m) => m === "manual" ? "manual" : "fault codes").join(", no ")}</li>)}</ul>
            )}
          </div>
        </div>
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer font-medium text-ink">How this report is built</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">{h.method.map((m) => <li key={m}>{m}</li>)}</ul>
        </details>
      </div>
    </Card>
  );
}

/* ---------- 5. Pilot tracker ---------- */
export function TrackerStep({ t, h, onAdd, onConfirm }: { t: Tracker; h: LineHealth | null;
  onAdd: (r: ResultIn) => Promise<void>; onConfirm: (id: string) => Promise<void> }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    setError(null);
    try { await fn(); } catch (e) { setError(e); } finally { setBusy(null); }
  };
  const recorded = new Set(t.results.map((r) => r.summary));
  const suggestions = h ? suggestedResults(h).filter((s) => !recorded.has(s.summary)) : [];
  return (
    <Card>
      <CardHeader title="5. Pilot tracker" subtitle={`Started ${t.pilot.start_date} · baseline ${t.impact.baseline.start} to ${t.impact.baseline.end}, pilot ${t.impact.pilot.start} to ${t.impact.pilot.end}`}
        actions={<Button size="sm" variant="primary" onClick={() => run("pdf", () => download(pilotPdfPath(t.pilot.id), t.report_filename))}>Download pilot report</Button>} />
      <div className="space-y-4 p-4">
        {error != null && <ErrorNotice error={error} />}
        {t.source_note && <p role="note" className="text-sm text-ink" data-source-changed>{t.source_note}</p>}
        <ImpactTiles impact={t.impact} />
        <Table>
          <thead><tr><Th>Measure</Th><Th>Baseline</Th><Th>Pilot</Th><Th>Change</Th></tr></thead>
          <tbody>
            {t.compare.map((k) => {
              const c = changeLabel(k);
              return (
                <tr key={k.key}>
                  <Td>{k.label}</Td>
                  <Td className="tabular-nums">{k.baseline == null ? "Not captured" : isCount(k.key) ? k.baseline : hours(k.baseline)}</Td>
                  <Td className="tabular-nums">{k.now == null ? "—" : isCount(k.key) ? k.now : hours(k.now)}</Td>
                  <Td><Badge tone={c.tone === "good" ? "success" : c.tone === "bad" ? "danger" : "neutral"}>{c.text}</Badge></Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
        <p className="text-sm text-ink">{t.impact.message}</p>
        <HowWeGotThis impact={t.impact} />
        <h3 className="text-sm font-semibold text-ink">Results ({t.confirmed} confirmed, {t.waiting} waiting)</h3>
        {t.results.length === 0 ? <p className="text-sm text-ink-muted">No results yet. Record one below; a person at the plant confirms it.</p> : (
          <ul className="divide-y divide-line rounded-lg border border-line">
            {t.results.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <div className="min-w-0 text-sm">
                  <p className="text-ink">{r.summary}</p>
                  <p className="text-xs text-ink-muted">{r.evidence_ids.length} evidence row{r.evidence_ids.length === 1 ? "" : "s"}{h ? `: ${rowsLabel(r.evidence_ids, h.labels, 3)}` : ""}</p>
                </div>
                {r.confirmed ? <Badge tone="success">Confirmed {r.confirmed_at?.slice(0, 10)}</Badge>
                  : <Button size="sm" disabled={busy === r.id} onClick={() => run(r.id, () => onConfirm(r.id))}>Confirm</Button>}
              </li>
            ))}
          </ul>
        )}
        {suggestions.length > 0 && (
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">From the report</h3>
            {suggestions.map((s) => (
              <div key={s.summary} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-line-strong px-3 py-2 text-sm">
                <span>{s.summary}</span>
                <Button size="sm" disabled={busy === s.summary} onClick={() => run(s.summary, () => onAdd(s))}>Record result</Button>
              </div>
            ))}
          </div>
        )}
        <AddResult onAdd={(r) => run("add", () => onAdd(r))} />
        <p className="text-xs text-ink-muted">A result counts on the pilot report only after a person at the plant confirms it. Confirmed parts found and stops avoided are added as evidence to the matching success criterion on the pilot plan.</p>
      </div>
    </Card>
  );
}

function AddResult({ onAdd }: { onAdd: (r: ResultIn) => Promise<void> }) {
  const [summary, setSummary] = useState("");
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState<ResultIn["unit"]>("hours");
  const v = Number(value);
  const ok = summary.trim().length > 0 && value !== "" && Number.isFinite(v) && v >= 0;
  return (
    <form className="grid gap-2 md:grid-cols-[1fr_8rem_8rem_auto] md:items-end" onSubmit={(e) => {
      e.preventDefault();
      if (!ok) return;
      onAdd({ kind: unit === "hours" ? "stop_avoided" : unit === "parts" ? "parts_found" : "other", value: v, unit,
        summary: summary.trim(), evidence_ids: [] }).then(() => { setSummary(""); setValue(""); });
    }}>
      <Field label="Result"><Input value={summary} maxLength={300} placeholder="Avoided a 6-hour stop" onChange={(e) => setSummary(e.target.value)} /></Field>
      <Field label="Value"><Input inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} /></Field>
      <Field label="Unit">
        <Select value={unit} onChange={(e) => setUnit(e.target.value as ResultIn["unit"])}>
          {(["hours", "parts", "faults", "machines", "usd", "count"] as const).map((u) => <option key={u} value={u}>{u}</option>)}
        </Select>
      </Field>
      <Button type="submit" disabled={!ok}>Record result</Button>
    </form>
  );
}
