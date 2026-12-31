"use client";
/** /try/mine (brief 189): one stop log, read and worked out in this browser. No fetch, no storage unless the person
 *  clicks "Keep this and invite my team" (then the file waits in this browser for the import after sign-up). */
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { saveHandoff, signupHref } from "./handoff";
import { ReadingNotes } from "@/features/reading/notes";
import { SourceLabel } from "./source-label";
import {
  FIELDS, analyze, autoMap, findHeader, mappingReady, readFile, type DateOrder, type Decimal, type FieldKey, type Mapping, type StopLogResult,
} from "./stop-log";

const NONE = "-1";
const mins = (n: number) => `${n.toLocaleString("en-US", { maximumFractionDigits: 1 })} min`;

function Result({ r, file }: { r: StopLogResult; file: File }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const max = Math.max(1, ...r.perDay.map((d) => d.minutes));
  const keep = async () => {
    setBusy(true); setErr(null);
    try { await saveHandoff(file); window.location.assign(signupHref); } catch {
      setBusy(false); setErr("This browser would not keep the file for sign-up. Sign up, then import the same file from the Data page.");
    }
  };
  return (
    <Card aria-label="Your result" className="space-y-0">
      <CardHeader title="Your minutes lost" subtitle={<>Your file, not saved. Worked out in this browser from {file.name}.</>} actions={<SourceLabel kind="yours" />} />
      {r.stops === 0 ? (
        <p className="px-4 py-4 text-sm text-ink">No usable stops yet. Check the columns above; every row we skipped is listed below.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 px-4 py-3 md:grid-cols-4">
            <Stat label="Minutes lost" value={r.totalMinutes.toLocaleString("en-US")} hint={`${r.stops} stops`} tone="danger" />
            <Stat label="Per day (baseline)" value={r.baseline.minutesPerDay.toLocaleString("en-US")} hint={`${r.baseline.from} to ${r.baseline.to}, ${r.baseline.days} days`} />
            <Stat label="MTTR" value={mins(r.mttrMinutes)} hint="Average minutes per stop" />
            <Stat label="Rows skipped" value={r.skipped.length} hint={`of ${r.rowsRead} rows read`} tone={r.skipped.length ? "accent" : undefined} />
          </div>
          <div className="border-t border-line px-4 py-3" aria-label="Biggest repeat loss">
            <h3 className="text-sm font-semibold">Biggest repeat loss</h3>
            {r.biggest ? (
              <p className="mt-1 text-sm text-ink">
                <span className="font-medium">{r.biggest.machine}</span>: {r.biggest.reason}, {r.biggest.count} times, {mins(r.biggest.minutes)} in total
                ({Math.round((r.biggest.minutes / r.totalMinutes) * 100)}% of everything lost).
              </p>
            ) : <p className="mt-1 text-sm text-ink-muted">No machine and reason repeats in this file.</p>}
          </div>
          <div className="border-t border-line px-4 py-3">
            <h3 className="text-sm font-semibold">Minutes lost per day</h3>
            <p className="text-xs text-ink-muted">The baseline window is every day from the first to the last stop in your file, days with no stops counted as zero.</p>
            <ul aria-label="Minutes lost per day" className="mt-2 space-y-1">
              {r.perDay.map((d) => (
                <li key={d.date} className="flex items-center gap-2 text-sm">
                  <span className="w-24 shrink-0 font-mono text-xs text-ink-muted">{d.date}</span>
                  <span className="h-3 rounded bg-accent" style={{ width: `${Math.max(d.minutes ? 2 : 0, (d.minutes / max) * 60)}%` }} aria-hidden />
                  <span className="tabular-nums">{mins(d.minutes)}</span>
                  <span className="text-xs text-ink-faint">{d.stops} {d.stops === 1 ? "stop" : "stops"}</span>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
      <div className="border-t border-line px-4 py-3" aria-label="Skipped rows">
        <h3 className="text-sm font-semibold">Rows we skipped, and why</h3>
        {r.skipped.length === 0 ? <p className="mt-1 text-sm text-ink-muted">None. Every row was used.</p> : (
          <div className="mt-2"><Table>
            <thead><tr><Th>Row in your file</Th><Th>Why</Th></tr></thead>
            <tbody>{r.skipped.map((s) => <tr key={s.row}><Td>{s.row}</Td><Td>{s.reason}</Td></tr>)}</tbody>
          </Table></div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3">
        <Button variant="primary" disabled={busy} onClick={() => void keep()}>{busy ? "Getting ready…" : "Keep this and invite my team"}</Button>
        <span className="text-xs text-ink-muted">Leads to sign-up with this file ready to import. Until you click, nothing leaves this browser.</span>
      </div>
      {err && <p role="alert" className="px-4 pb-3 text-sm text-danger">{err}</p>}
    </Card>
  );
}

export default function MinePage() {
  const [file, setFile] = useState<File | null>(null);
  const [rows, setRows] = useState<string[][] | null>(null);
  const [headerRow, setHeaderRow] = useState(0);
  const [map, setMap] = useState<Mapping>({});
  const [order, setOrder] = useState<DateOrder>();
  const [decimal, setDecimal] = useState<Decimal>();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function choose(f: File | null) {
    setFile(f); setRows(null); setError(null); setOrder(undefined); setDecimal(undefined);
    if (!f) return;
    setBusy(true);
    try {
      const t = await readFile(f);
      const h = findHeader(t);
      setRows(t); setHeaderRow(h); setMap(autoMap(t[h] ?? []));
    } catch (e) { setError(e instanceof Error ? e.message : "That file could not be read."); } finally { setBusy(false); }
  }

  const headers = rows?.[headerRow] ?? [];
  const result = useMemo(() => (rows && mappingReady(map) ? analyze(rows, headerRow, map, order, decimal) : null), [rows, headerRow, map, order, decimal]);
  const sample = rows?.slice(headerRow + 1, headerRow + 6) ?? [];

  return (
    <main className="mx-auto max-w-3xl space-y-4 px-4 py-8">
      <header>
        <p className="text-xs font-semibold text-accent-strong">Racklore AI · try it</p>
        <h1 className="mt-1 text-xl font-semibold">Try it on your stop log</h1>
        <p className="mt-1 text-ink-muted">
          <span className="mr-2"><SourceLabel kind={rows ? "yours" : "choose"} /></span>
          The file stays in your browser. It is not uploaded, not saved and not sent anywhere. Read only.
        </p>
      </header>
      <Card className="px-4 py-4">
        <h2 className="text-sm font-semibold">1. Your stop log</h2>
        <div className="mt-2 grid gap-3 md:grid-cols-3">
          <div className="md:col-span-2">
            <Field label="CSV, TSV or Excel .xlsx (up to 20 MB)" hint="Title rows and blank lines are fine. We look for a start time and an end time or a duration.">
              <Input type="file" aria-label="Stop log file" accept=".csv,.tsv,.txt,.xlsx,.xlsm" className="py-1.5" onChange={(e) => void choose(e.target.files?.[0] ?? null)} />
            </Field>
          </div>
          <Field label="How the plant writes dates">
            <Select aria-label="Date order" value={order ?? result?.order ?? "month_first"} onChange={(e) => setOrder(e.target.value as DateOrder)}>
              <option value="month_first">Month first: 11/02/2026 is Nov 2</option>
              <option value="day_first">Day first: 02/11/2026 is Nov 2</option>
            </Select>
          </Field>
        </div>
        {busy && <p className="mt-2 text-sm text-ink-muted">Reading…</p>}
      </Card>
      {error != null && <ErrorNotice error={error} />}
      {rows && (
        <Card aria-label="Column mapping">
          <CardHeader title="2. Check the columns" subtitle="Placed by the words in your headers. Change any that are wrong." actions={<SourceLabel kind="yours" />} />
          <div className="grid gap-3 px-4 py-3 md:grid-cols-3">
            {FIELDS.map((f) => (
              <Field key={f.key} label={`${f.label} (${f.need})`}>
                <Select aria-label={f.label} value={String(map[f.key] ?? NONE)}
                  onChange={(e) => setMap((m) => { const n = { ...m }; const v = Number(e.target.value); if (v < 0) delete n[f.key as FieldKey]; else n[f.key as FieldKey] = v; return n; })}>
                  <option value={NONE}>Not in my file</option>
                  {headers.map((h, i) => <option key={i} value={i}>{h.trim() || `Column ${i + 1}`}</option>)}
                </Select>
              </Field>
            ))}
          </div>
          {!mappingReady(map) && <p role="status" className="px-4 pb-3 text-sm text-ink">Choose a stop start column, and either a stop end or a duration column.</p>}
          <div className="border-t border-line px-4 py-3">
            <p className="mb-2 text-xs text-ink-muted">First rows of your file, as read (header on row {headerRow + 1}):</p>
            <Table>
              <thead><tr>{headers.map((h, i) => <Th key={i}>{h || `Column ${i + 1}`}{(Object.entries(map) as [FieldKey, number][]).filter(([, v]) => v === i).map(([k]) => <span key={k} className="ml-1"><Badge tone="info">{k}</Badge></span>)}</Th>)}</tr></thead>
              <tbody>{sample.map((r, ri) => <tr key={ri}>{headers.map((_, i) => <Td key={i}>{r[i] ?? ""}</Td>)}</tr>)}</tbody>
            </Table>
          </div>
        </Card>
      )}
      {result && <ReadingNotes readings={result.readings} onSwitch={(s) => { if (s.decimal) setDecimal(s.decimal); if (s.dateOrder) setOrder(s.dateOrder); }} />}
      {result && file && rows && <Result r={result} file={file} />}
    </main>
  );
}
