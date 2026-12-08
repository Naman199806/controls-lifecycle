"use client";
/**
 * /machines/[id]/fault-trace?code=: the PLC logic behind a fault code, with live values (brief 92).
 * Fixed rules decide (rules.fault_trace): which tag the code means, which rungs set it, which condition is true
 * or false now. The AI explanation is labelled and only rewords that. Read-only: nothing here writes to a PLC.
 */
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, ButtonLink, Card, CardHeader, CatalogNo, EmptyState, Field, Input, PageHeader, Skeleton, Stat, StatusPill, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { explainFaultTrace, getAvailability, getFaultTrace, watchFaultTrace } from "./api";
import {
  AI_LABEL, EFFECT_LABEL, EFFECT_TONE, METHOD_LABEL, POLL_MS, ROLE_LABEL, codeProblem, conditionRows, deviceHref, exportHelp,
  faultStateText, liveHeadline, troubleshootHref,
} from "./logic";
import { scenarioFrom } from "./mock";
import { ConditionList, RungView } from "./rung-view";
import type { Explanation, FaultTrace, PartAvailability, WatchResult } from "./types";

const enc = encodeURIComponent;

type Phase<T> = { state: "idle" } | { state: "loading" } | { state: "error"; error: unknown } | { state: "done"; data: T };

/** Machine sub-navigation. Brief 90's shared MachineTabs replaces this after merge (integration note). */
function MachineTabs({ machineId }: { machineId: string }) {
  const tab = "inline-flex h-10 items-center whitespace-nowrap border-b-2 px-3 text-sm font-medium md:h-9";
  const other = cx(tab, "border-transparent text-ink-muted hover:text-ink");
  return (
    <nav aria-label="Machine sections" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      <Link href={`/machines/${enc(machineId)}`} className={other}>Overview</Link>
      <Link href={`/machines/${enc(machineId)}/troubleshoot`} className={other}>Troubleshoot</Link>
      <Link href={`/machines/${enc(machineId)}/fault-trace`} aria-current="page" className={cx(tab, "border-accent text-ink")}>PLC logic</Link>
      <Link href={`/machines/${enc(machineId)}/manuals`} className={other}>Manuals</Link>
      <Link href={`/machines/${enc(machineId)}/retrofit`} className={other}>Retrofit</Link>
    </nav>
  );
}

function LogicNotImported({ trace, machineId }: { trace: FaultTrace; machineId: string }) {
  return (
    <div className="space-y-4">
      <EmptyState title="PLC logic not imported for this machine" body={trace.message}
        action={<ButtonLink href={`/machines/${enc(machineId)}`} variant="primary">Upload a PLC program</ButtonLink>} />
      <Card>
        <CardHeader title="How to export the logic" subtitle="Only exports with program logic can be traced to rungs." />
        <ul className="divide-y divide-line">
          {exportHelp(trace.formats).map((h) => (
            <li key={h.vendor} className="px-4 py-3">
              <p className="text-sm font-semibold text-ink">{h.vendor}</p>
              <p className="mt-0.5 text-sm text-ink-muted">{h.text}</p>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

function Ambiguous({ trace, onPick }: { trace: FaultTrace; onPick: (tag: string) => void }) {
  return (
    <Card>
      <CardHeader title={`${trace.fault_code} matches more than one tag`} subtitle={trace.message} />
      <ul className="divide-y divide-line">
        {trace.matches.map((m) => (
          <li key={m.tag} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="font-mono text-sm font-semibold">{m.tag}</p>
              <p className="text-xs text-ink-muted">{m.evidence}</p>
            </div>
            <Button size="sm" onClick={() => onPick(m.tag)}>Trace this tag</Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function NoMatch({ trace, onTag }: { trace: FaultTrace; onTag: (tag: string) => void }) {
  const [tag, setTag] = useState("");
  return (
    <Card>
      <CardHeader title={`No tag found for ${trace.fault_code}`} subtitle={trace.message} />
      <form className="flex flex-col gap-2 px-4 pb-4 sm:flex-row sm:items-end"
        onSubmit={(e) => { e.preventDefault(); if (tag.trim()) onTag(tag.trim()); }}>
        <Field label="Trace a tag by name" hint="For example Flt_Capper_Jam or Alarm[12]">
          <Input value={tag} onChange={(e) => setTag(e.target.value)} className="font-mono" maxLength={200} />
        </Field>
        <Button type="submit" disabled={!tag.trim()}>Trace tag</Button>
      </form>
    </Card>
  );
}

function PartsPanel({ trace, machineId, avail }: { trace: FaultTrace; machineId: string; avail: PartAvailability[] | null }) {
  if (!trace.parts.length) {
    return (
      <Card>
        <CardHeader title="Parts behind the inputs" />
        <p className="px-4 pb-4 text-sm text-ink-muted">No condition of these rungs reads a module input directly.</p>
      </Card>
    );
  }
  const links = new Map(trace.part_links.map((l) => [l.module, l]));
  return (
    <Card>
      <CardHeader title="Parts behind the inputs" subtitle="Each input in these rungs, resolved through aliases to its card." />
      <ul className="divide-y divide-line">
        {trace.parts.map((p) => {
          const link = links.get(p.module);
          const a = avail?.find((x) => x.catalog_number === p.catalog_number);
          return (
            <li key={p.module} className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-sm font-semibold">{p.module}{p.slot != null && <span className="font-normal text-ink-muted"> · slot {p.slot}</span>}</p>
                  {p.catalog_number && <p><CatalogNo>{p.catalog_number}</CatalogNo>{p.vendor && <span className="text-xs text-ink-muted"> · {p.vendor}</span>}</p>}
                </div>
                <Badge tone={EFFECT_TONE[p.effect]}>{EFFECT_LABEL[p.effect]}</Badge>
              </div>
              <p className="font-mono text-[11px] text-ink-faint">{p.addresses.join(", ")} · {p.tags.join(", ")}</p>
              {a ? (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusPill status={a.lifecycle.status} label={a.lifecycle.label} />
                  <span className={cx("font-medium", a.on_shelf_total === 0 ? "text-danger" : "text-ink")}>{a.summary}</span>
                </div>
              ) : avail && <p className="text-xs text-ink-muted">No stock or lifecycle record for this part yet.</p>}
              <div className="flex flex-wrap gap-2">
                {link?.device_id && <ButtonLink href={deviceHref(link.device_id)} size="sm">Device page</ButtonLink>}
                <ButtonLink href={troubleshootHref(machineId, trace.fault_code)} size="sm">Troubleshoot {trace.fault_code}</ButtonLink>
                {p.catalog_number && <ButtonLink href={`/spares?catalog=${enc(p.catalog_number)}`} size="sm" variant="ghost">See spares</ButtonLink>}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function ExplainCard({ phase, onExplain, canExplain }: { phase: Phase<Explanation>; onExplain: () => void; canExplain: boolean }) {
  return (
    <Card>
      <CardHeader title="In plain words" subtitle="Explains the rungs above; it never decides anything."
        actions={phase.state !== "done" && <Button size="sm" onClick={onExplain} disabled={!canExplain || phase.state === "loading"}>
          {phase.state === "loading" ? "Explaining…" : "Explain this fault"}</Button>} />
      <div className="space-y-3 px-4 pb-4">
        {phase.state === "idle" && <p className="text-sm text-ink-muted">Get a short explanation of when this fault turns on and what to look at, cited to the rungs.</p>}
        {phase.state === "loading" && <div className="space-y-2" aria-busy="true"><Skeleton className="h-4" /><Skeleton className="h-4 w-3/4" /><Skeleton className="h-4 w-1/2" /></div>}
        {phase.state === "error" && <ErrorNotice error={phase.error} />}
        {phase.state === "done" && (() => {
          const e = phase.data;
          const loto = e.safety.find((s) => s.key === "loto");
          return (
            <>
              <Badge tone={e.label === AI_LABEL ? "accent" : "neutral"}>{e.label}</Badge>
              {loto && (
                <div role="note" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-ink">
                  <span className="font-semibold">Lockout/tagout first. </span>{loto.text}
                  <span className="block text-xs text-ink-muted">{loto.source}</span>
                </div>
              )}
              <p className="text-sm text-ink">{e.summary}</p>
              {e.right_now && <p className="text-sm text-ink"><span className="font-semibold">Right now: </span>{e.right_now.replace(/^Right now:?\s*/i, "")}</p>}
              {e.checks.length > 0 && (
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">What to look at</p>
                  <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm">{e.checks.map((c, i) => <li key={i}>{c}</li>)}</ol>
                </div>
              )}
              <p className="text-xs text-ink-muted">Cited: {e.citations.map((c) => <span key={c} className="mr-2 font-mono">{c}</span>)}</p>
              {e.safety.filter((s) => s.key !== "loto").map((s) => (
                <p key={s.key} className="text-xs text-ink-muted">{s.text} <span className="text-ink-faint">({s.source})</span></p>
              ))}
              {e.dropped > 0 && <p className="text-xs text-ink-muted">{e.dropped} unsafe sentence{e.dropped === 1 ? " was" : "s were"} removed by the safety rules.</p>}
            </>
          );
        })()}
      </div>
    </Card>
  );
}

function TraceBody({ trace, machineId, watch, onWatch, explain, onExplain, avail, now }: {
  trace: FaultTrace; machineId: string; watch: Phase<WatchResult>; onWatch: () => void;
  explain: Phase<Explanation>; onExplain: () => void; avail: PartAvailability[] | null; now: number;
}) {
  const top = trace.matches[0];
  const watching = watch.state === "done" && watch.data.available;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Fault tag" value={<span className="font-mono text-base">{trace.tag}</span>} hint={trace.tag_view?.description ?? undefined} />
        <Stat label="Fault bit" value={faultStateText(trace).replace("Fault bit ", "")} tone={trace.fault_active ? "danger" : undefined}
          hint={trace.live.connected ? "From the collector" : "No collector connected"} />
        <Stat label="Turned on by" value={`${trace.setters.length} rung${trace.setters.length === 1 ? "" : "s"}`}
          hint={trace.upstream.length ? `${trace.upstream.length} upstream` : undefined} />
        <Stat label="Turned off by" value={`${trace.resetters.length} rung${trace.resetters.length === 1 ? "" : "s"}`} hint={`${trace.readers.length} more read it`} />
      </div>

      {top && (
        <p className="text-xs text-ink-muted">
          <Badge tone="neutral">Rule</Badge>{" "}Found by {top.evidence}
          {top.also.length > 0 && <> (also {top.also.map((m) => METHOD_LABEL[m as keyof typeof METHOD_LABEL]?.toLowerCase() ?? m).join(", ")})</>}
          {!trace.alarm_map_available && " · No HMI alarm map imported."}
        </p>
      )}

      <Card>
        <div className="flex flex-col gap-3 px-4 py-3 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-ink">{liveHeadline(trace)}</p>
            <p className="text-xs text-ink-muted">
              Values older than {trace.live.stale_after_s} s are shown as stale, never as current. {trace.read_only_note}
            </p>
            {watch.state === "done" && <p className="mt-1 text-xs text-ink">{watch.data.message}</p>}
            {watch.state === "error" && <ErrorNotice error={watch.error} className="mt-2" />}
          </div>
          {watching ? <Badge tone="success">Watching · refreshes every {POLL_MS / 1000} s</Badge>
            : <Button onClick={onWatch} disabled={watch.state === "loading"}>{watch.state === "loading" ? "Asking the collector…" : "Watch live values"}</Button>}
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader title={ROLE_LABEL.sets} subtitle={`Rungs that set ${trace.tag}`} />
            <div className="space-y-5 px-4 pb-4">
              {trace.setters.length ? trace.setters.map((r) => <RungView key={r.citation} rung={r} now={now} />)
                : <p className="text-sm text-ink-muted">No rung writes this tag. It may be written by the HMI or another controller.</p>}
            </div>
          </Card>
          {trace.upstream.length > 0 && (
            <Card>
              <CardHeader title="What drives those conditions" subtitle="Rungs behind internal bits and timers, followed up to two levels." />
              <div className="space-y-5 px-4 pb-4">{trace.upstream.map((r) => <RungView key={r.citation} rung={r} now={now} />)}</div>
            </Card>
          )}
          <Card>
            <CardHeader title="Every condition" subtitle="True conditions pass power toward the fault; false ones block it." />
            <div className="px-4 pb-2"><ConditionList rows={conditionRows(trace)} now={now} /></div>
          </Card>
          {trace.resetters.length > 0 && (
            <Card>
              <CardHeader title={ROLE_LABEL.resets} subtitle="Rungs that reset or unlatch it" />
              <div className="space-y-5 px-4 pb-4">{trace.resetters.map((r) => <RungView key={r.citation} rung={r} now={now} />)}</div>
            </Card>
          )}
          {trace.readers.length > 0 && (
            <Card>
              <CardHeader title="Also reads it" subtitle="Cross-reference: rungs and lines that use this tag" />
              <ul className="flex flex-wrap gap-2 px-4 pb-4">
                {trace.readers.map((r, i) => (
                  <li key={i} className="rounded border border-line px-2 py-1 font-mono text-xs">{r.citation}{r.instruction ? ` · ${r.instruction}` : ""}</li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <div className="space-y-4">
          <PartsPanel trace={trace} machineId={machineId} avail={avail} />
          <ExplainCard phase={explain} onExplain={onExplain} canExplain={trace.setters.length + trace.resetters.length > 0} />
        </div>
      </div>
      <p className="text-xs text-ink-faint">Rule {trace.policy_version} · {trace.sources.join(" · ")}</p>
    </div>
  );
}

export function FaultTraceView({ machineId, initialCode, initialTag, mock }: {
  machineId: string; initialCode?: string | null; initialTag?: string | null; mock?: string | null;
}) {
  const scenario = scenarioFrom(mock);
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const machineName = ctx.data?.machine.name ?? "";
  const [input, setInput] = useState(initialCode ?? "");
  const [query, setQuery] = useState<{ code: string; tag: string | null } | null>(
    initialCode?.trim() ? { code: initialCode.trim(), tag: initialTag ?? null } : null);
  const [touched, setTouched] = useState(false);
  const trace = useLoad(() => (ctx.data && query ? getFaultTrace(machineId, machineName, query.code, query.tag, scenario)
    : new Promise<null>((r) => { if (!query) r(null); })), [machineId, machineName, query, scenario]);
  const [watch, setWatch] = useState<Phase<WatchResult>>({ state: "idle" });
  const [explain, setExplain] = useState<Phase<Explanation>>({ state: "idle" });
  const [now, setNow] = useState(() => Date.now());
  const catalogs = (trace.data?.parts ?? []).map((p) => p.catalog_number ?? "").filter(Boolean);
  const avail = useLoad(() => getAvailability(catalogs).catch(() => []), [catalogs]);
  const watching = watch.state === "done" && watch.data.available;
  const reloadRef = useRef(trace.reload);
  useEffect(() => { reloadRef.current = trace.reload; });

  useEffect(() => {
    if (!watching) return;
    const id = setInterval(() => { reloadRef.current(); setNow(Date.now()); }, POLL_MS);
    return () => clearInterval(id);
  }, [watching]);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  function submit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (codeProblem(input)) return;
    setWatch({ state: "idle" });
    setExplain({ state: "idle" });
    setQuery({ code: input.trim(), tag: null });
  }

  async function startWatch() {
    if (!query || !trace.data) return;
    setWatch({ state: "loading" });
    try { setWatch({ state: "done", data: await watchFaultTrace(machineId, query.code, query.tag, trace.data) }); }
    catch (error) { setWatch({ state: "error", error }); }
  }

  async function runExplain() {
    if (!query || !trace.data) return;
    setExplain({ state: "loading" });
    try { setExplain({ state: "done", data: await explainFaultTrace(machineId, query.code, query.tag, trace.data) }); }
    catch (error) { setExplain({ state: "error", error }); }
  }

  if (ctx.error) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} />;
  const { machine, line, plant } = ctx.data;
  const problem = touched ? codeProblem(input) : null;

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: machine.name, href: `/machines/${enc(machine.id)}` },
        { label: "PLC logic" },
      ]} />
      <PageHeader title={machine.name} eyebrow={<>{line.name} · {plant.name}</>}
        description="See the PLC logic behind a fault code: the rungs that turn it on, every condition resolved to its input and card, and live values when a collector is connected. Read-only: nothing is written to the controller." />
      <MachineTabs machineId={machine.id} />

      <form onSubmit={submit} className="mb-5 flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="sm:w-72">
          <Field label="Fault code" hint={problem ?? "As the HMI shows it, for example E-104"}>
            <Input value={input} onChange={(e) => setInput(e.target.value)} placeholder="E-104" className="font-mono" maxLength={80}
              aria-invalid={!!problem} />
          </Field>
        </div>
        <Button type="submit" variant="primary">Show PLC logic</Button>
        {query?.tag && <span className="text-xs text-ink-muted">Tag picked: <span className="font-mono">{query.tag}</span></span>}
      </form>

      {!query ? (
        <EmptyState title="Type a fault code to see its logic"
          body="We find the alarm tag from the HMI alarm map or the program's descriptions and comments, then show every rung that sets it." />
      ) : trace.error ? <ErrorNotice error={trace.error} /> : !trace.data ? (
        <div className="space-y-4" aria-busy="true">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>
          <Skeleton className="h-40" />
          <SkeletonRows rows={4} />
        </div>
      ) : trace.data.status === "logic_not_imported" ? <LogicNotImported trace={trace.data} machineId={machine.id} />
        : trace.data.status === "ambiguous" ? <Ambiguous trace={trace.data} onPick={(tag) => setQuery({ code: query.code, tag })} />
          : trace.data.status === "no_match" ? <NoMatch trace={trace.data} onTag={(tag) => setQuery({ code: query.code, tag })} />
            : <TraceBody trace={trace.data} machineId={machine.id} watch={watch} onWatch={startWatch} explain={explain}
              onExplain={runExplain} avail={avail.data} now={now} />}
    </div>
  );
}
