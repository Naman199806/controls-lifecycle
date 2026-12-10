"use client";
/** Stops found in work orders (brief 149): for a line with no stop log, find the breakdowns in the CMMS work
 *  orders with fixed rules, then a person reviews and confirms the list once. Read-only toward the CMMS. */
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, PageHeader, Skeleton, Stat, Table, Td, Th,
} from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { confirmDerivedStops, findDerivedStops } from "./api";
import {
  CAP_MINUTES, fileProblem, formatMinutes, formatStart, LABEL, METHOD_SHORT, methodLabels, methodNote, methodTone,
  parseAssets, totalMinutes,
} from "./logic";
import { SAMPLE_CSV, SAMPLE_LINE_ASSETS, SAMPLE_NAME } from "./sample";
import type { DerivedStopsConfirmed, DerivedStopsFound, DerivedStopsOptions, DerivedStopsStop } from "./types";

export function DerivedStopsView() {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [assetsText, setAssetsText] = useState("");
  const [found, setFound] = useState<DerivedStopsFound | null>(null);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [reviewer, setReviewer] = useState("");
  const [busy, setBusy] = useState<"find" | "confirm" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [confirmed, setConfirmed] = useState<DerivedStopsConfirmed | null>(null);
  const usedAssets = useRef("");

  const opts = (text = assetsText): DerivedStopsOptions => ({ lineAssets: parseAssets(text), capMinutes: CAP_MINUTES });

  async function find(f: File, text = assetsText) {
    usedAssets.current = parseAssets(text).join("\n");
    setBusy("find"); setError(null); setFound(null); setConfirmed(null); setExcluded(new Set());
    try {
      setFound(await findDerivedStops(f, opts(text)));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  function choose(f: File | undefined) {
    if (!f || busy) return;
    const problem = fileProblem(f);
    if (problem) { setError(new Error(problem)); return; }
    setFile(f);
    find(f);
  }

  function trySample() {
    const text = SAMPLE_LINE_ASSETS.join("\n");
    const f = new File([SAMPLE_CSV], SAMPLE_NAME, { type: "text/csv" });
    setAssetsText(text); setFile(f);
    find(f, text);
  }

  function toggle(ref: string) {
    setExcluded((cur) => {
      const next = new Set(cur);
      if (next.has(ref)) next.delete(ref); else next.add(ref);
      return next;
    });
  }

  async function confirm() {
    if (!file || !found || !reviewer.trim()) return;
    setBusy("confirm"); setError(null);
    try {
      setConfirmed(await confirmDerivedStops(file, opts(), excluded, reviewer, found));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  function reset() {
    setFile(null); setFound(null); setConfirmed(null); setExcluded(new Set()); setError(null);
    if (input.current) input.current.value = "";
  }

  const included = found ? found.stops.filter((s) => !excluded.has(s.ref)) : [];

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader
        eyebrow="Impact baseline"
        title={LABEL}
        description="No stop log on this line? Its breakdowns are in your CMMS work orders. Fixed rules find them and time them; you check the list once, and it becomes the line's stop history for the before-and-after numbers. Racklore reads the export; it never writes to your CMMS."
      />

      {confirmed ? (
        <ConfirmedCard c={confirmed} onAgain={reset} />
      ) : (
        <Card>
          <CardHeader title="1. Add a work-order export" subtitle="A CSV from Maximo, Fiix, SAP PM or MaintainX: breakdowns and PM work mixed is fine." />
          <div className="grid gap-4 px-4 py-3 md:grid-cols-2">
            <div className="space-y-2">
              <Field label="Work-order CSV" hint={file ? <span className="font-mono">{file.name}</span> : "Up to 5 MB. One line, a few months."}>
                <input ref={input} type="file" accept=".csv,.txt,text/csv" disabled={!!busy}
                  onChange={(e) => choose(e.target.files?.[0])}
                  className="block w-full text-sm text-ink file:mr-3 file:h-10 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3 file:text-sm file:font-medium file:text-ink hover:file:bg-surface-sunken md:file:h-9" />
              </Field>
              {!API_CONFIGURED && !file && (
                <Button variant="ghost" onClick={trySample} disabled={!!busy}>Try the sample export</Button>
              )}
            </div>
            <Field label="Machines on this line (optional)" hint="One per line, as your CMMS names them. Work orders on other assets are left out.">
              <textarea value={assetsText} onChange={(e) => setAssetsText(e.target.value)} rows={4} disabled={!!busy}
                onBlur={() => { if (file && !busy && parseAssets(assetsText).join("\n") !== usedAssets.current) find(file); }}
                className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                placeholder={"Filler\nCapper\nLabeler"} />
            </Field>
          </div>
        </Card>
      )}

      {error ? <ErrorNotice error={error} /> : null}

      {busy === "find" && (
        <Card className="space-y-2 px-4 py-3" aria-busy="true" aria-label="Finding stops">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
        </Card>
      )}

      {!found && !busy && !confirmed && !error && (
        <EmptyState title="No work orders read yet"
          body="Add a CMMS export above. Each work order is checked by fixed rules: its type, priority, the words in its title and notes (English and Spanish), whether a PM schedule opened it, and whether its machine is on this line." />
      )}

      {found && !confirmed && (
        <>
          <p className="rounded-lg border border-line bg-surface-sunken px-4 py-3 text-sm text-ink-muted">
            <span className="font-semibold text-ink">{found.label}. </span>{found.not_a_stop_log}
          </p>

          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Work orders read" value={found.work_orders} hint={`${found.format} export`} />
            <Stat label="Breakdowns found" value={found.breakdown_orders} hint={`${found.work_orders - found.breakdown_orders} left out, reasons below`} />
            <Stat label="Stops after merging" value={found.stops.length} hint="Overlapping orders on one machine are one stop" tone="accent" />
            <Stat label="Stop minutes" value={totalMinutes(included)} hint={`${included.length} included`} />
          </div>

          <Card>
            <CardHeader title="2. Check each stop"
              subtitle="Untick any that was not a real stop. Timing comes from the most trusted field each order has." />
            {found.stops.length === 0 ? (
              <div className="px-4 py-3">
                <EmptyState title="No breakdowns found" body="Every work order was planned work, on another asset, or had no stop words. The reasons are listed below." />
              </div>
            ) : (
              <>
                <div className="hidden md:block">
                  <Table aria-label={LABEL}>
                    <thead>
                      <tr>
                        <Th className="w-16">Include</Th><Th>Machine</Th><Th>Started</Th><Th className="text-right">Length</Th>
                        <Th>Timed by</Th><Th>Work orders</Th><Th>Why it is a stop</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {found.stops.map((s) => (
                        <tr key={s.ref} className={cx(excluded.has(s.ref) && "opacity-50")}>
                          <Td><IncludeBox stop={s} on={!excluded.has(s.ref)} toggle={toggle} /></Td>
                          <Td className="font-medium">{s.machine}</Td>
                          <Td className="whitespace-nowrap tabular-nums">{formatStart(s.start)}</Td>
                          <Td className="text-right tabular-nums">{formatMinutes(s.minutes)}</Td>
                          <Td><MethodBadge stop={s} /></Td>
                          <Td className="font-mono text-[13px]">{s.work_orders.join(", ")}{s.fault_code && <span className="ml-1 text-ink-faint">· {s.fault_code}</span>}</Td>
                          <Td><Reasons stop={s} /></Td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
                <ul className="space-y-2 px-4 py-3 md:hidden" aria-label={LABEL}>
                  {found.stops.map((s) => (
                    <li key={s.ref} className={cx("rounded-lg border border-line px-3 py-2", excluded.has(s.ref) && "opacity-50")}>
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="font-medium text-ink">{s.machine}</p>
                          <p className="text-xs tabular-nums text-ink-muted">{formatStart(s.start)} · {formatMinutes(s.minutes)}</p>
                        </div>
                        <IncludeBox stop={s} on={!excluded.has(s.ref)} toggle={toggle} />
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        <MethodBadge stop={s} />
                        <span className="font-mono text-xs text-ink-muted">{s.work_orders.join(", ")}</span>
                      </div>
                      <div className="mt-2"><Reasons stop={s} /></div>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>

          <LeftOut found={found} />

          <Card>
            <CardHeader title="3. Confirm the list" subtitle="Once, with your name. Only confirmed stops count toward the impact numbers." />
            <div className="space-y-3 px-4 py-3">
              <p className="rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink">{methodNote(included, found.cap_minutes)}</p>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                <div className="sm:w-72">
                  <Field label="Your name">
                    <Input value={reviewer} onChange={(e) => setReviewer(e.target.value)} maxLength={120} placeholder="Maintenance planner" />
                  </Field>
                </div>
                <Button variant="primary" onClick={confirm} disabled={!reviewer.trim() || busy !== null}>
                  {busy === "confirm" ? "Confirming…" : `Confirm ${included.length} ${included.length === 1 ? "stop" : "stops"}`}
                </Button>
              </div>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}

function IncludeBox({ stop, on, toggle }: { stop: DerivedStopsStop; on: boolean; toggle: (ref: string) => void }) {
  return (
    <label className="inline-flex h-10 w-10 cursor-pointer items-center justify-center md:h-8 md:w-8">
      <input type="checkbox" checked={on} onChange={() => toggle(stop.ref)} className="h-4 w-4 accent-[var(--color-accent)]"
        aria-label={`Include the ${stop.machine} stop at ${formatStart(stop.start)}`} />
    </label>
  );
}

function MethodBadge({ stop }: { stop: DerivedStopsStop }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1" title={stop.notes.join("\n")}>
      <Badge tone={methodTone(stop.duration_method)}>{METHOD_SHORT[stop.duration_method]}</Badge>
      {stop.capped && <Badge tone="accent">Capped</Badge>}
      {stop.work_orders.length > 1 && <Badge>Merged {stop.work_orders.length}</Badge>}
    </span>
  );
}

function Reasons({ stop }: { stop: DerivedStopsStop }) {
  return (
    <ul className="space-y-0.5 text-xs text-ink-muted">
      {stop.reasons.filter((r) => r.for_breakdown).map((r) => <li key={r.text}>{r.text}</li>)}
    </ul>
  );
}

function LeftOut({ found }: { found: DerivedStopsFound }) {
  const out = found.considered.filter((c) => !c.is_breakdown);
  if (out.length === 0 && found.rejected.length === 0) return null;
  return (
    <Card>
      <details className="group">
        <summary className="flex min-h-10 cursor-pointer items-center justify-between px-4 py-3 text-sm font-semibold text-ink">
          <span>Left out: {out.length} work {out.length === 1 ? "order" : "orders"}{found.rejected.length ? `, ${found.rejected.length} unreadable rows` : ""}</span>
          <span className="text-xs font-normal text-ink-muted group-open:hidden">Show reasons</span>
        </summary>
        <ul className="divide-y divide-line border-t border-line">
          {out.map((c) => (
            <li key={c.work_order_id} className="px-4 py-2 text-sm">
              <span className="font-mono text-[13px] text-ink">{c.work_order_id}</span>
              {c.asset && <span className="ml-2 text-ink-muted">{c.asset}</span>}
              <span className="ml-2 text-ink-muted">: {c.reasons.filter((r) => !r.for_breakdown).map((r) => r.text).join("; ")}</span>
            </li>
          ))}
          {found.rejected.map((r) => (
            <li key={`row-${r.row}`} className="px-4 py-2 text-sm text-ink-muted">Row {r.row}: {r.reason}</li>
          ))}
        </ul>
      </details>
    </Card>
  );
}

function ConfirmedCard({ c, onAgain }: { c: DerivedStopsConfirmed; onAgain: () => void }) {
  const labels = methodLabels();
  return (
    <Card>
      <CardHeader title={`${c.included.length} stops confirmed by ${c.reviewed_by}`} subtitle={c.label}
        actions={<Button variant="secondary" onClick={onAgain}>Check another export</Button>} />
      <div className="space-y-3 px-4 py-3 text-sm">
        <p className="rounded-md bg-success-soft px-3 py-2 text-ink">{c.method_note}</p>
        <p className="text-ink-muted">
          These feed the impact numbers (MTTR, repeat stops, downtime minutes recovered) the same way a stop log would.
          The pilot report prints the sentence above next to every number built on them.
        </p>
        <ul className="grid gap-1 text-xs text-ink-muted sm:grid-cols-2">
          {Object.entries(labels).map(([m, l]) => (
            <li key={m}><span className="font-medium text-ink">{METHOD_SHORT[m as keyof typeof METHOD_SHORT]}:</span> {l}</li>
          ))}
        </ul>
        {c.excluded_refs.length > 0 && <p className="text-ink-muted">Excluded by the reviewer: <span className="font-mono">{c.excluded_refs.join(", ")}</span></p>}
        <p className="text-xs text-ink-faint">Export SHA-256 <span className="font-mono">{c.file_sha256.slice(0, 16)}…</span> · {c.storage_note}</p>
      </div>
    </Card>
  );
}
