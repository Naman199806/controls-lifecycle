"use client";
import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, EmptyState, Input, PageHeader, Stat, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { explainDrift, getChart, listEvents, listParameters, setSpec, uploadProcessCsv, uploadSpecCsv } from "./api";
import { ControlChart } from "./control-chart";
import {
  AI_LABEL, RULE_LABEL, counts, fileProblem, fmtNum, fmtSpan, fmtTime, importSummary, parseSpec, sortParameters, specText,
  statusOf, withUnit,
} from "./logic";
import type { ExplainResult, ProcessEvent, ProcessParameter } from "./types";

const enc = encodeURIComponent;

/** Machine sub-navigation. Overview and Manuals are the existing pages; Process is this tab. */
function MachineTabs({ machineId }: { machineId: string }) {
  const tab = "inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium md:h-9";
  return (
    <nav aria-label="Machine sections" className="mb-5 flex gap-1 border-b border-line">
      <Link href={`/machines/${enc(machineId)}`} className={cx(tab, "border-transparent text-ink-muted hover:text-ink")}>Overview</Link>
      <Link href={`/machines/${enc(machineId)}/manuals`} className={cx(tab, "border-transparent text-ink-muted hover:text-ink")}>Manuals</Link>
      <Link href={`/machines/${enc(machineId)}/process`} aria-current="page" className={cx(tab, "border-accent text-ink")}>Process</Link>
    </nav>
  );
}

function StatusBadge({ status }: { status: string }) {
  const s = statusOf(status);
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

function ParameterList({ params, selected, onSelect }: { params: ProcessParameter[]; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Parameter</Th><Th>Status</Th><Th className="text-right">Last value</Th><Th>Spec</Th><Th className="text-right">Cpk</Th></tr></thead>
          <tbody>
            {params.map((p) => (
              <tr key={p.id} aria-selected={p.id === selected} className={cx("cursor-pointer", p.id === selected ? "bg-accent-soft" : "hover:bg-surface-sunken")}
                onClick={() => onSelect(p.id)}>
                <Td>
                  <button type="button" className="text-left font-medium text-ink underline-offset-2 hover:underline" onClick={() => onSelect(p.id)}>{p.name}</button>
                  <div className="text-xs text-ink-muted tabular-nums">{p.sample_count.toLocaleString("en-US")} samples{p.unit ? ` · ${p.unit}` : ""}</div>
                </Td>
                <Td><StatusBadge status={p.status} />{p.flag_count > 0 && <div className="mt-0.5 text-xs text-ink-muted">{p.flag_count} rule flag{p.flag_count === 1 ? "" : "s"}</div>}</Td>
                <Td className="text-right tabular-nums">{withUnit(p.last_value, p.unit)}</Td>
                <Td className="text-xs text-ink-muted tabular-nums">{specText(p)}</Td>
                <Td className="text-right tabular-nums">{fmtNum(p.cpk, 2)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {params.map((p) => (
          <li key={p.id}>
            <button type="button" onClick={() => onSelect(p.id)} aria-pressed={p.id === selected}
              className={cx("flex w-full items-start justify-between gap-3 rounded-lg border px-4 py-3 text-left shadow-card",
                p.id === selected ? "border-accent bg-accent-soft" : "border-line bg-surface")}>
              <span className="min-w-0">
                <span className="block font-medium text-ink">{p.name}</span>
                <span className="block text-xs text-ink-muted tabular-nums">{withUnit(p.last_value, p.unit)} · {specText(p)}</span>
              </span>
              <StatusBadge status={p.status} />
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function SpecEditor({ p, onSaved }: { p: ProcessParameter; onSaved: (p: ProcessParameter) => void }) {
  const [lsl, setLsl] = useState(p.lsl?.toString() ?? "");
  const [usl, setUsl] = useState(p.usl?.toString() ?? "");
  const [target, setTarget] = useState(p.target?.toString() ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const parsed = parseSpec(lsl, usl, target);
  const problem = typeof parsed === "string" ? parsed : null;
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (typeof parsed === "string") return;
    setBusy(true); setError(null);
    try { onSaved(await setSpec(p.id, parsed)); } catch (err) { setError(err); } finally { setBusy(false); }
  }
  const field = "flex flex-col gap-1 text-xs text-ink-muted";
  return (
    <form onSubmit={save} className="space-y-2">
      <div className="grid grid-cols-3 gap-2">
        <label className={field}>LSL{p.unit ? ` (${p.unit})` : ""}<Input inputMode="decimal" value={lsl} onChange={(e) => setLsl(e.target.value)} /></label>
        <label className={field}>Target<Input inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} /></label>
        <label className={field}>USL{p.unit ? ` (${p.unit})` : ""}<Input inputMode="decimal" value={usl} onChange={(e) => setUsl(e.target.value)} /></label>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" className="h-10 md:h-8" disabled={busy || problem != null}>{busy ? "Saving…" : "Save limits"}</Button>
        <span className="text-xs text-ink-muted">
          {problem ?? (p.spec_source ? `Current limits from ${p.spec_source === "csv" ? "a spec file" : "a person"}${p.spec_note ? ` (${p.spec_note})` : ""}.` : "Leave all three empty to remove the limits.")}
        </span>
      </div>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

function AiNote({ parameterId }: { parameterId: string }) {
  const [state, setState] = useState<{ busy: boolean; result?: ExplainResult; error?: unknown }>({ busy: false });
  if (state.result && !state.result.available) {
    return <p className="text-xs text-ink-muted">No likely-cause note: {state.result.reason}</p>;
  }
  if (state.result?.available) {
    return (
      <div className="space-y-1 rounded-md border border-line bg-surface-sunken px-3 py-2">
        <Badge tone="accent">{AI_LABEL}</Badge>
        <p className="text-sm text-ink">{state.result.text}</p>
        {state.result.citations.length > 0 && <p className="text-xs text-ink-muted">Sources: {state.result.citations.join(", ")}</p>}
        <p className="text-xs text-ink-faint">A suggestion to check, not a finding. The flags above come from fixed rules.</p>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="ghost" className="h-10 md:h-8" disabled={state.busy}
        onClick={async () => { setState({ busy: true }); try { setState({ busy: false, result: await explainDrift(parameterId) }); } catch (error) { setState({ busy: false, error }); } }}>
        {state.busy ? "Asking…" : "Suggest likely causes (AI)"}
      </Button>
      <span className="text-xs text-ink-faint">Uses this machine&apos;s manuals and past work orders when the assistant can reach them.</span>
      {state.error != null && <ErrorNotice error={state.error} />}
    </div>
  );
}

const FLAGS_SHOWN = 6;
const EVENTS_SHOWN = 10;

function MoreButton({ hidden, onClick }: { hidden: number; onClick: () => void }) {
  if (hidden <= 0) return null;
  return <Button size="sm" variant="ghost" className="h-10 md:h-8" onClick={onClick}>Show {hidden} more</Button>;
}

function ParameterDetail({ id, onChanged }: { id: string; onChanged: (p: ProcessParameter) => void }) {
  const chart = useLoad(() => getChart(id), [id]);
  const [allFlags, setAllFlags] = useState(false);
  if (chart.error != null) return <ErrorNotice error={chart.error} />;
  if (!chart.data) return <SkeletonRows rows={6} label="Loading chart" />;
  const c = chart.data, p = c.parameter;
  // Newest first, spec breaks and rule flags together; the full list stays one click away.
  const reasons = [
    ...c.spec_events.map((e) => ({ key: `s-${e.start_ts}`, at: e.start_ts, spec: e, flag: null })),
    ...c.flags.map((f) => ({ key: `f-${f.rule_id}-${f.start_index}`, at: f.start_ts, spec: null, flag: f })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  const shown = allFlags ? reasons : reasons.slice(0, FLAGS_SHOWN);
  return (
    <Card>
      <CardHeader
        title={<span className="flex flex-wrap items-center gap-2">{p.name}{p.unit && <span className="font-normal text-ink-muted">({p.unit})</span>}<StatusBadge status={c.status} /></span>}
        subtitle={c.limits ? `Centre ${withUnit(c.limits.center, p.unit)} · control limits ${fmtNum(c.limits.lcl)} to ${fmtNum(c.limits.ucl)} · baseline ${c.baseline?.n ?? 0} samples` : c.note || "Not enough data for control limits yet."}
        actions={<Badge>{RULE_LABEL}</Badge>}
      />
      <div className="space-y-5 px-4 py-3">
        <ControlChart chart={c} />

        <div className="grid gap-4 lg:grid-cols-2">
          <section aria-labelledby={`spec-${id}`} className="space-y-2">
            <h3 id={`spec-${id}`} className="text-sm font-semibold text-ink">Spec limits</h3>
            <SpecEditor key={`${p.id}-${p.lsl}-${p.usl}-${p.target}`} p={p} onSaved={(np) => { onChanged(np); chart.reload(); }} />
          </section>
          <section aria-labelledby={`cap-${id}`} className="space-y-1">
            <h3 id={`cap-${id}`} className="text-sm font-semibold text-ink">Capability</h3>
            {c.capability ? (
              <>
                <p className="text-sm tabular-nums text-ink">Cpk {fmtNum(c.capability.cpk, 2)} <span className="text-ink-muted">(baseline period)</span>
                  {c.capability.ppk != null && <> · Ppk {fmtNum(c.capability.ppk, 2)} <span className="text-ink-muted">(all samples)</span></>}</p>
                <p className="text-xs text-ink-faint">{c.capability.source}</p>
              </>
            ) : <p className="text-xs text-ink-muted">Set spec limits to see Cpk.</p>}
            {c.limits && <p className="text-xs text-ink-faint">Limits: {c.limits.source}</p>}
          </section>
        </div>

        <section aria-labelledby={`flags-${id}`} className="space-y-2">
          <h3 id={`flags-${id}`} className="text-sm font-semibold text-ink">Why it is flagged</h3>
          {c.flags.length === 0 && c.spec_events.length === 0 ? (
            <p className="text-sm text-ink-muted">No rule flags and no out-of-spec samples in this window.</p>
          ) : (
            <ul className="divide-y divide-line rounded-md border border-line">
              {shown.map(({ key, spec: e, flag: f }) => e ? (
                <li key={key} className="px-3 py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2"><Badge tone="danger">{e.kind === "above_usl" ? "Above USL" : "Below LSL"}</Badge>
                    <span className="tabular-nums text-ink">peak {withUnit(e.peak, p.unit)} · {e.sample_count} sample{e.sample_count === 1 ? "" : "s"}</span></div>
                  <div className="text-xs text-ink-muted">{fmtSpan(e.start_ts, e.end_ts)} · {e.source}</div>
                </li>
              ) : f ? (
                <li key={key} className="px-3 py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2"><Badge tone="accent">{f.title}</Badge>
                    <span className="text-ink">{f.description}</span></div>
                  <div className="text-xs text-ink-muted tabular-nums">{fmtSpan(f.start_ts, f.end_ts)} · {f.sample_count} sample{f.sample_count === 1 ? "" : "s"}</div>
                  <div className="text-xs text-ink-faint">{f.source}</div>
                </li>
              ) : null)}
            </ul>
          )}
          <MoreButton hidden={allFlags ? 0 : reasons.length - shown.length} onClick={() => setAllFlags(true)} />
          {c.flags_truncated > 0 && <p className="text-xs text-ink-muted">{c.flags_truncated} more flags not listed.</p>}
          {(c.flags.length > 0 || c.spec_events.length > 0) && <AiNote key={id} parameterId={id} />}
        </section>
      </div>
    </Card>
  );
}

function EventsList({ events }: { events: ProcessEvent[] }) {
  const [all, setAll] = useState(false);
  if (events.length === 0) return <p className="px-4 py-3 text-sm text-ink-muted">No events. Rule flags and out-of-spec runs appear here after an import.</p>;
  const shown = all ? events : events.slice(0, EVENTS_SHOWN);
  return (
    <>
    <ul className="divide-y divide-line">
      {shown.map((e) => (
        <li key={e.id} className="px-4 py-2.5 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={e.kind === "out_of_spec" ? "danger" : "accent"}>{e.title}</Badge>
            <span className="font-medium text-ink">{e.parameter_name}</span>
            {e.peak != null && <span className="tabular-nums text-ink-muted">peak {withUnit(e.peak, e.unit)}</span>}
            <span className="text-xs text-ink-muted tabular-nums">{fmtSpan(e.start_ts, e.end_ts)}</span>
          </div>
          <div className="text-xs text-ink-faint">{e.citation}</div>
        </li>
      ))}
    </ul>
    {!all && events.length > shown.length && <div className="border-t border-line px-2 py-1"><MoreButton hidden={events.length - shown.length} onClick={() => setAll(true)} /></div>}
    </>
  );
}

export function ProcessView({ machineId }: { machineId: string }) {
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const params = useLoad(() => listParameters(machineId), [machineId]);
  const events = useLoad(() => listEvents(machineId), [machineId]);
  const [rows, setRows] = useState<ProcessParameter[] | null>(null);
  const [picked, setSelected] = useState<string | null>(null);
  const [upload, setUpload] = useState<{ busy?: boolean; message?: string; rejected?: string[]; error?: unknown }>({});
  const [chartKey, setChartKey] = useState(0);
  const dataInput = useRef<HTMLInputElement>(null);
  const specInput = useRef<HTMLInputElement>(null);

  const all = rows ?? params.data ?? null;
  const sorted = useMemo(() => sortParameters(all ?? []), [all]);
  const n = useMemo(() => counts(all ?? []), [all]);
  const selected = picked != null && sorted.some((p) => p.id === picked) ? picked : (sorted[0]?.id ?? null);

  function refresh() { setRows(null); params.reload(); events.reload(); setChartKey((k) => k + 1); }

  async function onFile(file: File, kind: "data" | "spec") {
    const problem = fileProblem(file);
    if (problem) { setUpload({ error: new Error(problem) }); return; }
    setUpload({ busy: true });
    try {
      if (kind === "data") {
        const r = await uploadProcessCsv(machineId, file);
        setUpload({ message: `${file.name}: ${importSummary(r)}`, rejected: r.rejected.slice(0, 5).map((x) => `Row ${x.row}, ${x.column}: ${x.reason}`) });
      } else {
        const r = await uploadSpecCsv(machineId, file);
        setUpload({ message: `${file.name}: spec limits set for ${r.applied.length} parameter${r.applied.length === 1 ? "" : "s"}.`,
          rejected: r.rejected.slice(0, 5).map((x) => `Row ${x.row}: ${x.reason}`) });
      }
      refresh();
    } catch (error) { setUpload({ error }); }
  }

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  const { machine, line, plant } = ctx.data;
  const hasAny = (all?.length ?? 0) > 0;
  const dataButton = (
    <Button variant="primary" className="h-10" disabled={upload.busy} onClick={() => dataInput.current?.click()}>
      {upload.busy ? "Importing…" : "Import process data"}
    </Button>
  );

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: machine.name, href: `/machines/${enc(machine.id)}` },
        { label: "Process" },
      ]} />
      <PageHeader
        title={machine.name}
        eyebrow={<>{line.name} · {plant.name}</>}
        description="Process parameters from historian, MES or PLC-log exports, watched against spec. Control limits, Cpk and every flag come from fixed SPC rules, each citing its source. Nothing is written back to the plant."
        actions={<>
          <input ref={dataInput} type="file" className="sr-only" aria-label="Process data CSV" accept=".csv,.txt,text/csv" disabled={upload.busy}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f, "data"); }} />
          <input ref={specInput} type="file" className="sr-only" aria-label="Spec limits CSV" accept=".csv,.txt,text/csv" disabled={upload.busy}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f, "spec"); }} />
          <Button className="h-10" disabled={upload.busy || !hasAny} onClick={() => specInput.current?.click()}>Import spec limits</Button>
          {dataButton}
        </>}
      />
      <MachineTabs machineId={machine.id} />

      <div className="space-y-6">
        {(upload.message || upload.error != null) && (
          <Card className="space-y-1 px-4 py-3" aria-live="polite">
            {upload.message && <p className="text-sm text-ink">{upload.message}</p>}
            {upload.rejected?.map((r) => <p key={r} className="text-xs text-ink-muted">{r}</p>)}
            {upload.error != null && <ErrorNotice error={upload.error} />}
          </Card>
        )}

        {params.error != null && !all ? <ErrorNotice error={params.error} /> : !all ? <SkeletonRows rows={6} label="Loading parameters" /> : !hasAny ? (
          <EmptyState title="No process data yet"
            body="Import a CSV export from your historian, MES or PLC log: a timestamp column plus one column per parameter (unit in the header, e.g. “Hold pressure (bar)”), or tag / value / time rows. Then add spec limits from a small CSV or type them in."
            action={dataButton} />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Stat label="Parameters" value={n.total} hint="Watched on this machine" />
              <Stat label="Out of spec" value={n.outOfSpec} tone={n.outOfSpec ? "danger" : undefined} hint="Samples beyond LSL / USL" />
              <Stat label="Drifting" value={n.drifting} tone={n.drifting ? "accent" : undefined} hint="SPC rule flags, in spec" />
              <Stat label="In control" value={n.inControl} hint={n.noData ? `${n.noData} need more data` : "No rule flags"} />
            </div>
            <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
              <Card className="min-w-0 self-start">
                <CardHeader title="Parameters" subtitle="Problems first. Select one to see its control chart." />
                <div className="px-4 py-3 md:p-0"><ParameterList params={sorted} selected={selected} onSelect={setSelected} /></div>
              </Card>
              <div className="min-w-0">
                {selected && <ParameterDetail key={`${selected}-${chartKey}`} id={selected}
                  onChanged={(p) => { setRows((cur) => (cur ?? all ?? []).map((r) => (r.id === p.id ? p : r))); events.reload(); }} />}
              </div>
            </div>
            <Card>
              <CardHeader title="Events" subtitle="Rule flags and out-of-spec runs, newest first. Each cites its rule or limit." />
              {events.error != null ? <div className="px-4 py-3"><ErrorNotice error={events.error} /></div>
                : !events.data ? <div className="px-4 py-3"><SkeletonRows rows={3} label="Loading events" /></div>
                : <EventsList events={events.data} />}
            </Card>
            <p className="text-xs text-ink-faint">Times in UTC. Last evaluated {fmtTime(sorted[0]?.evaluated_at)}.</p>
          </>
        )}
      </div>
    </div>
  );
}
