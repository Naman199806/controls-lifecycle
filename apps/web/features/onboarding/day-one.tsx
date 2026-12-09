"use client";
/** Day-one report (brief 118): drop the CMMS export and the spares sheet exactly as they come out of the plant's
 *  systems, and see what we found with what you have. Numbers come from the API (rules.line_health,
 *  rules.repeat_faults); machine matches and failure codes wait for a person; nothing is written back to a CMMS. */
import { PartChip } from "@/components/parts/part-chip";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Stat, StatusPill, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { confirmCode, runDayOne, saveAlias } from "./day-one-api";
import { ACCEPTS, BASIS_LABEL, codeToConfirm, machineChoices, readSummary, rulesLine, tiles } from "./day-one-logic";
import type { DayOne, FileSummary, NameMatch, Suggestion } from "./day-one-types";
import { hours, money, rowsLabel } from "./pilot-logic";

const READ_ONLY = "Read-only: we read the file as it is and never write anything back to your CMMS or storeroom system.";

function FilePick({ id, label, hint, file, onPick }: { id: string; label: string; hint: string; file: File | null;
  onPick: (f: File | null) => void }) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line bg-surface p-4 text-sm">
      <h3 className="font-semibold text-ink">{label}</h3>
      <p className="text-ink-muted">{hint}</p>
      <div className="mt-auto flex flex-wrap items-center gap-2 pt-1">
        <label htmlFor={id} className="inline-flex h-10 cursor-pointer items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken focus-within:ring-2 focus-within:ring-accent md:h-9">
          {file ? "Choose another file" : "Choose file"}
          <input id={id} type="file" className="sr-only" accept={ACCEPTS} onChange={(e) => onPick(e.target.files?.[0] ?? null)} />
        </label>
        <span className="min-w-0 truncate text-xs text-ink-muted" aria-live="polite">{file ? file.name : "CSV or XLSX, as exported"}</span>
      </div>
    </div>
  );
}

function HowWeRead({ title, f }: { title: string; f: FileSummary }) {
  const lines = [rulesLine("Dates", f.date_rules), rulesLine("Downtime", f.downtime_rules)].filter(Boolean) as string[];
  return (
    <div className="space-y-1 text-xs text-ink-muted">
      <p className="font-medium text-ink">{title}: {f.filename}</p>
      <p>{readSummary(f)}</p>
      {lines.map((l) => <p key={l}>{l}</p>)}
      {f.missing_fields.length > 0 && <p>No column for: {f.missing_fields.join(", ").replaceAll("_", " ")}. The report works with what is there.</p>}
    </div>
  );
}

function ReviewRow({ m, machines, onSave }: { m: NameMatch; machines: { id: string; name: string }[];
  onSave: (raw: string, machineId: string) => Promise<void> }) {
  const choices = machineChoices(m, machines);
  const [pick, setPick] = useState(m.candidates[0]?.machine_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const id = `alias-${m.normalised.replace(/\W+/g, "-")}`;
  return (
    <li className="grid gap-2 px-4 py-3 md:grid-cols-[1fr_16rem_auto] md:items-end">
      <div className="min-w-0">
        <p className="text-sm font-medium text-ink">“{m.raw}”{" "}
          <Badge tone={m.status === "none" ? "danger" : "info"}>{m.status === "none" ? "No close match" : `Best match ${Math.round(m.score * 100)}%`}</Badge>
        </p>
        <p className="text-xs text-ink-muted">{m.rows} work order{m.rows === 1 ? "" : "s"} · {hours(m.impact_hours)} h of downtime · {money(m.impact_cost)}</p>
      </div>
      <Field label="Which machine is it?">
        <Select id={id} value={pick} onChange={(e) => setPick(e.target.value)}>
          <option value="">Pick a machine</option>
          {choices.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </Select>
      </Field>
      <Button disabled={!pick || busy} onClick={async () => {
        setBusy(true); setError(null);
        try { await onSave(m.raw, pick); } catch (e) { setError(e); setBusy(false); }
      }}>Confirm</Button>
      {error != null && <div className="md:col-span-3"><ErrorNotice error={error} /></div>}
    </li>
  );
}

function SuggestionRow({ s, labels, onConfirm }: { s: Suggestion; labels: Record<string, string>; onConfirm: (code: string) => Promise<void> }) {
  const [edit, setEdit] = useState<string | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <li className="grid gap-2 px-4 py-3 md:grid-cols-[1fr_14rem_auto] md:items-end">
      <div className="min-w-0 text-sm">
        <p className="text-ink">Work orders that say “{s.label}” on {s.machines.join(", ")} <span className="text-ink-muted">({s.occurrences} times)</span></p>
        <p className="text-xs text-ink-muted">{rowsLabel(s.evidence, labels, 3)}</p>
      </div>
      <Field label="Failure code">
        <Input value={edit ?? s.code} maxLength={40} onChange={(e) => setEdit(e.target.value)} className="font-mono" />
      </Field>
      <Button disabled={busy || !s.id} onClick={async () => {
        setBusy(true); setError(null);
        try { await onConfirm(codeToConfirm(s, edit)); } catch (e) { setError(e); setBusy(false); }
      }}>Confirm code</Button>
      {error != null && <div className="md:col-span-3"><ErrorNotice error={error} /></div>}
    </li>
  );
}

export function DayOneReport({ d, machines, onAlias, onCode }: { d: DayOne; machines: { id: string; name: string }[];
  onAlias: (raw: string, machineId: string) => Promise<void>; onCode: (id: string, code: string) => Promise<void> }) {
  const f = d.faults;
  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <p className="text-lg font-semibold leading-snug text-ink">{d.headline.text}</p>
        <p className="text-xs text-ink-muted">Rule verdict: a fixed sentence from the rules, filled with the numbers below. Report date {d.as_of}, cost of downtime {money(d.cost_per_hour)} an hour ({d.cost_source}).</p>
      </div>
      {d.history && (
        <p role="note" className={d.history.enough ? "text-sm text-ink-muted" : "rounded-md border border-line-strong bg-info-soft px-3 py-2 text-sm text-info"}>
          {d.history.text}
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles(d).map((t) => <Stat key={t.label} label={t.label} value={t.value} hint={t.hint} tone={t.tone} />)}
      </div>

      <section aria-labelledby="d1-parts" className="space-y-2">
        <h3 id="d1-parts" className="text-sm font-semibold text-ink">Discontinued and end-of-life parts</h3>
        {d.parts.rows.length === 0 ? <p className="text-sm text-ink-muted">None found yet. {d.missing.includes("plc") ? "Add the PLC project to list the installed parts." : "No installed part is discontinued or end of life."}</p> : (
          <Table>
            <thead><tr><Th>Status</Th><Th>Catalog no.</Th><Th className="hidden md:table-cell">Machine / device</Th><Th>Spares</Th><Th className="hidden lg:table-cell">Rows</Th></tr></thead>
            <tbody>
              {d.parts.rows.map((r) => (
                <tr key={r.device_id}>
                  <Td><StatusPill status={r.lifecycle_status} /></Td>
                  <Td><PartChip catalog={r.catalog_number} /><span className="block text-xs text-ink-muted md:hidden">{r.machine} / {r.device_name}</span></Td>
                  <Td className="hidden md:table-cell">{r.machine} / {r.device_name}</Td>
                  <Td>{r.spares_on_shelf == null ? "Not checked" : r.spares_on_shelf === 0 ? <Badge tone="danger">No spare</Badge> : `${r.spares_on_shelf} on shelf`}</Td>
                  <Td className="hidden text-xs text-ink-muted lg:table-cell">{r.spare_evidence.length ? rowsLabel(r.spare_evidence, d.labels, 2) : r.spares_on_shelf == null ? "—" : "Not on the spares sheet"}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </section>

      <section aria-labelledby="d1-faults" className="space-y-2">
        <h3 id="d1-faults" className="text-sm font-semibold text-ink">Top repeat faults, {f.since} to {f.until} · {hours(f.total_hours)} h · {money(f.total_cost)}</h3>
        {f.rows.length === 0 ? <p className="text-sm text-ink-muted">No repeat faults in the work orders provided.</p> : (
          <Table>
            <thead><tr><Th>Machine</Th><Th>Fault</Th><Th className="hidden md:table-cell">Grouped by</Th><Th className="hidden md:table-cell">Times</Th><Th className="hidden md:table-cell">Hours</Th><Th>Cost</Th><Th className="hidden lg:table-cell">Rows</Th></tr></thead>
            <tbody>
              {f.rows.map((r) => (
                <tr key={`${r.machine}-${r.fault}`}>
                  <Td>{r.machine}{!r.machine_id && <span className="block text-xs text-ink-muted">Not matched to a machine yet</span>}
                    <span className="block text-xs text-ink-muted md:hidden">{r.occurrences} times · {hours(r.hours_lost)} h</span></Td>
                  <Td><span className="font-mono text-[13px]">{r.label}</span>{r.without_downtime > 0 && <span className="block text-xs text-ink-muted">{r.without_downtime} with no downtime recorded</span>}</Td>
                  <Td className="hidden text-xs md:table-cell">{BASIS_LABEL[r.basis]}</Td>
                  <Td className="hidden tabular-nums md:table-cell">{r.occurrences}</Td>
                  <Td className="hidden tabular-nums md:table-cell">{hours(r.hours_lost)}</Td>
                  <Td className="tabular-nums">{money(r.cost)}</Td>
                  <Td className="hidden text-xs text-ink-muted lg:table-cell">{rowsLabel(r.evidence, d.labels, 3)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </section>

      <Card>
        <CardHeader title="Machine names to check" subtitle={`${d.machines_applied.length} names matched on their own; these need a person, biggest downtime first. Your answer is reused on every upload.`} />
        {d.machines_review.length === 0
          ? <div className="p-4"><EmptyState title="Every machine name matched" body="Each name in the export matched one machine of this line." /></div>
          : <ul className="divide-y divide-line">{d.machines_review.map((m) => <ReviewRow key={m.raw} m={m} machines={machines} onSave={onAlias} />)}</ul>}
        {d.machines_applied.length > 0 && (
          <details className="border-t border-line px-4 py-3 text-xs text-ink-muted">
            <summary className="cursor-pointer font-medium text-ink">Matched on their own ({d.machines_applied.length})</summary>
            <ul className="mt-2 grid gap-1 md:grid-cols-2">
              {d.machines_applied.map((m) => <li key={m.raw}>“{m.raw}” → {m.machine} <span className="tabular-nums">({m.status === "alias" ? "you confirmed" : `${Math.round(m.score * 100)}%`})</span></li>)}
            </ul>
          </details>
        )}
      </Card>

      {d.suggestions.length > 0 && (
        <Card>
          <CardHeader title="Suggested failure codes" subtitle="The same fault written different ways. Confirm a code and these work orders group the same way every time." />
          <ul className="divide-y divide-line">{d.suggestions.map((s) => <SuggestionRow key={s.pattern} s={s} labels={d.labels} onConfirm={(code) => onCode(s.id!, code)} />)}</ul>
        </Card>
      )}

      <section aria-labelledby="d1-more" className="space-y-2">
        <h3 id="d1-more" className="text-sm font-semibold text-ink">What more data would add</h3>
        <ul className="list-disc space-y-1 pl-5 text-sm text-ink">{d.more_data.map((m) => <li key={m.key}>{m.text}</li>)}</ul>
      </section>

      <details className="rounded-lg border border-line bg-surface px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium text-ink">How we read your files ({d.issues_total} row note{d.issues_total === 1 ? "" : "s"})</summary>
        <div className="mt-3 space-y-3">
          {d.files.work_orders && <HowWeRead title="Work orders" f={d.files.work_orders} />}
          {d.files.spares && <HowWeRead title="Spares" f={d.files.spares} />}
          {d.issues.length > 0 && (
            <ul className="space-y-0.5 text-xs text-ink-muted">
              {d.issues.map((i) => <li key={`${i.kind}-${i.row}-${i.field}`}>{i.file} row {i.row}: {i.problem}{i.kept ? " (row still used)" : " (row left out)"}</li>)}
            </ul>
          )}
          <ul className="list-disc space-y-1 pl-5 text-xs text-ink-muted">{d.method.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      </details>
    </div>
  );
}

/** The day-one card on /onboard: two files, one button, the report. */
export function DayOneStep({ lineId, machines }: { lineId: string; machines: { id: string; name: string }[] }) {
  const [wo, setWo] = useState<File | null>(null);
  const [sp, setSp] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [report, setReport] = useState<DayOne | null>(null);
  const run = async () => {
    setBusy(true); setError(null);
    try { setReport(await runDayOne(lineId, { workOrders: wo, spares: sp })); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader title="Day-one report: your files as they are"
        subtitle="No cleanup needed. Junk rows, merged cells, mixed dates and units, and machine names typed ten ways are fine." />
      <div className="space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <FilePick id="d1-wo" label="CMMS work-order export" file={wo} onPick={setWo}
            hint="Any export from Maximo, SAP PM, Fiix, MaintainX or a spreadsheet: work order, machine, date, description, downtime if you have it." />
          <FilePick id="d1-sp" label="Spares sheet" file={sp} onPick={setSp}
            hint="Any storeroom list with a part number and, if you have it, the quantity on hand." />
        </div>
        <p className="text-xs text-ink-faint">{READ_ONLY} Missing a file is fine: the report shows what it can and what more data would add.</p>
        <Button variant="primary" disabled={busy} onClick={run}>{report ? "Build the report again" : "Build the day-one report"}</Button>
        {error != null && <ErrorNotice error={error} />}
        {busy && !report && <SkeletonRows rows={5} label="Reading your files" />}
        {report && <DayOneReport d={report} machines={machines}
          onAlias={async (raw, machineId) => { await saveAlias(lineId, { raw_name: raw, machine_id: machineId }); await run(); }}
          onCode={async (id, code) => { await confirmCode(id, code); await run(); }} />}
      </div>
    </Card>
  );
}
