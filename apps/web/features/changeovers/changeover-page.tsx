"use client";
/** The line's changeover log (brief 216): real time of every changeover, the trend per product pair, where the time goes
 *  step by step, weekly minutes and the SMED before/after check. All numbers come from the server's fixed rules. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, EmptyState, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createProject } from "@/features/projects/api";
import { changeovers } from "./api";
import { againstPlan, mins, pairKey, pairLabel, parseSteps, projectPrefill, STATUS_TEXT, stepsText, trend } from "./logic";
import { HBar } from "@/components/charts";
import type { Entry, Op, Overview, Pair, StepStat, Week } from "./types";
import { Needs } from "@/features/write-access/needs";
import { RawKeptNote } from "../raw-kept/lazy";
import { CameFrom } from "./values";

const AREA = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink";
const when = (iso: string) => new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const CHECK_TONE: Record<string, "success" | "danger" | "info" | "neutral"> = { working: "success", not_working: "danger", too_early: "info", no_baseline: "neutral" };

function Bars({ items, label }: { items: { key: string; name: string; value: number; text: string }[]; label: string }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-1 px-4 py-3" aria-label={label}>
      {items.map((i) => (
        <li key={i.key} className="grid grid-cols-[6.5rem_1fr_auto] items-center gap-2 text-sm">
          <span className="text-ink-muted">{i.name}</span>
          <HBar value={i.value} max={max} height="h-3" />
          <span className="tabular-nums text-ink">{i.text}</span>
        </li>
      ))}
    </ul>
  );
}

function StartProject({ lineId, pair, onDone }: { lineId: string; pair: Pair; onDone: () => void }) {
  const fill = projectPrefill(pair);
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(fill.title);
  const [description, setDescription] = useState(fill.description);
  const [owner, setOwner] = useState("");
  const [made, setMade] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (made) return <p role="status" className="px-4 py-3 text-sm">Project created. <Link className="font-medium text-accent-strong underline" href={`/lines/${encodeURIComponent(lineId)}/projects/${encodeURIComponent(made)}`}>Open the project</Link></p>;
  if (!open) return <Needs action="projects.edit" block><div className="px-4 py-3"><Button variant="primary" onClick={() => setOpen(true)}>Start an improvement project</Button></div></Needs>;
  return (
    <form className="space-y-3 px-4 py-3" aria-label="New improvement project" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true); setError(null);
      try {
        const p = await createProject(lineId, { title: title.trim(), kind: "improvement", owner_name: owner.trim(), description, kpi: "availability" });
        await changeovers.linkProject(lineId, { project_id: p.id, from_product: pair.from_product, to_product: pair.to_product });
        setMade(p.id);
        onDone();
      } catch (x) { setError(x); } finally { setBusy(false); }
    }}>
      <Field label="Title"><Input value={title} maxLength={200} required onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Description"><textarea className={AREA} rows={3} value={description} maxLength={4000} onChange={(e) => setDescription(e.target.value)} /></Field>
      <Field label="Owner"><Input value={owner} maxLength={120} required onChange={(e) => setOwner(e.target.value)} /></Field>
      {error != null && <ErrorNotice error={error} />}
      <Button type="submit" variant="primary" disabled={busy || !title.trim() || !owner.trim()}>Create project</Button>
    </form>
  );
}

function PairView({ lineId, data, pair, onChange }: { lineId: string; data: Overview; pair: Pair; onChange: () => void }) {
  const steps = pair.steps as unknown as StepStat[];
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card aria-label="Trend for this product pair">
        <CardHeader title={`Trend: ${pairLabel(pair)}`} subtitle={`Median ${mins(pair.median_minutes)} · best ${mins(pair.best_minutes)} · last ${mins(pair.last_minutes)}${pair.planned_minutes ? ` · planned ${mins(pair.planned_minutes)}` : ""}`} />
        <Bars label="Changeover minutes over time" items={trend(data.log, pair).slice(-12).map((e) => ({ key: e.key, name: when(e.start).split(",")[0], value: e.minutes!, text: mins(e.minutes) }))} />
      </Card>
      <Card aria-label="Where time goes">
        <CardHeader title="Where time goes" subtitle="Each step's median and best against its target. The 3 that vary most are marked." />
        {steps.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No steps tapped for this pair yet. Add standard steps below, then tap them on the floor.</p> : (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr><Th>Step</Th><Th>Median</Th><Th>Best</Th><Th>Target</Th></tr></thead>
              <tbody>
                {steps.map((s) => (
                  <tr key={s.id} data-testid="step-row">
                    <Td>{s.name}<span className="block text-xs text-ink-muted">{s.kind === "external" ? "External" : "Internal"}</span>
                      {pair.most_variable.includes(s.id) && <Badge tone="accent">Varies most</Badge>}</Td>
                    <Td>{mins(s.median)}</Td><Td>{mins(s.best)}</Td><Td>{s.target == null ? "none" : mins(s.target)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
        <StartProject key={pairKey(pair)} lineId={lineId} pair={pair} onDone={onChange} />
      </Card>
    </div>
  );
}

function LogRow({ lineId, e, onChange }: { lineId: string; e: Entry; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  const [crew, setCrew] = useState(e.crew);
  const [notes, setNotes] = useState(e.notes);
  const [error, setError] = useState<unknown>(null);
  async function save() {
    setError(null);
    const run_id = e.run_id ?? crypto.randomUUID();
    const base = { run_id, line_id: lineId, from_product: e.from_product, to_product: e.to_product };
    const op = (o: Pick<Op, "op" | "at"> & Partial<Op>): Op => ({ ...base, client_id: crypto.randomUUID(), ...o });
    const items = [op({ op: "details", at: e.start, crew, notes })];
    // A changeover nobody tapped has no record yet: make one with its detected times, then add the details.
    if (!e.run_id) items.unshift(op({ op: "start", at: e.start }), ...(e.end ? [op({ op: "finish", at: e.end })] : []));
    try {
      const bad = (await changeovers.sync(items)).find((r) => r.status === "rejected");
      if (bad) throw new Error(bad.message ?? "Not saved");
      onChange();
    } catch (x) { setError(x); }
  }
  return (
    <li className="px-4 py-3" data-testid="changeover-entry">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-h-11 w-full flex-wrap items-center gap-x-4 gap-y-1 text-left text-sm">
        <span className="font-medium text-ink">{pairLabel(e)}</span>
        <span className="text-ink-muted">{when(e.start)}{e.shift ? ` · shift ${e.shift}` : ""}{e.crew ? ` · ${e.crew}` : ""}</span>
        <span className="ml-auto tabular-nums text-ink">{mins(e.minutes)}{e.planned_minutes ? ` of ${e.planned_minutes} planned` : ""}</span>
        {e.status !== "done" && <Badge tone={e.status === "never_reached_rate" ? "danger" : "info"}>{STATUS_TEXT[e.status] ?? e.status}</Badge>}
      </button>
      {open && (
        <div className="mt-2 space-y-3 text-sm">
          <p className="text-ink-muted">{againstPlan(e)}{e.source === "floor" ? " Timed from the floor taps only." : ""}</p>
          {e.steps.length > 0 && (
            <ul aria-label="Steps" className="divide-y divide-line">
              {e.steps.map((s) => <li key={s.id} className="flex justify-between gap-3 py-1"><span>{s.name}</span><span className="tabular-nums">{s.minutes == null ? "not tapped" : mins(s.minutes)}{s.target ? ` (target ${s.target})` : ""}</span></li>)}
            </ul>
          )}
          <CameFrom entry={e} />
          <Field label="Crew"><Input value={crew} maxLength={200} onChange={(x) => setCrew(x.target.value)} /></Field>
          <Field label="Notes"><textarea className={AREA} rows={2} value={notes} maxLength={2000} onChange={(x) => setNotes(x.target.value)} /></Field>
          {error != null && <ErrorNotice error={error} />}
          <Button onClick={save}>Save crew and notes</Button>
        </div>
      )}
    </li>
  );
}

function Setup({ lineId, data, onChange }: { lineId: string; data: Overview; onChange: () => void }) {
  const s = data.setting;
  const [connection, setConnection] = useState(s?.connection_id ?? data.connections[0]?.id ?? "");
  const [product, setProduct] = useState(s?.product_address ?? "");
  const [count, setCount] = useState(s?.count_address ?? "");
  const [rate, setRate] = useState(s ? String(s.ideal_rate_per_min) : "");
  const [pct, setPct] = useState(String(s?.target_pct ?? 90));
  const def = data.templates.find((t) => !t.from_product && !t.to_product);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [planned, setPlanned] = useState(def?.planned_minutes ? String(def.planned_minutes) : "");
  const [text, setText] = useState(stepsText(def?.steps ?? []));
  const [msg, setMsg] = useState("");
  const [error, setError] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => {
    setError(null); setMsg("");
    try { await fn(); setMsg(done); onChange(); } catch (e) { setError(e); }
  };
  const addresses = data.connections.find((c) => c.id === connection)?.addresses ?? [];
  const parsed = parseSteps(text);
  return (
    <Card aria-label="Set up changeovers">
      <details open={!s}>
        <summary className="min-h-11 cursor-pointer px-4 py-3 text-sm font-semibold text-ink">Set up: tags, ideal rate and standard steps</summary>
        <div className="grid gap-6 px-4 pb-4 md:grid-cols-2">
          <form className="space-y-3" aria-label="Detection settings" onSubmit={(e) => {
            e.preventDefault();
            void run(() => changeovers.saveSetting(lineId, { connection_id: connection || null, product_address: product.trim() || null, count_address: count.trim() || null,
              ideal_rate_per_min: Number(rate), target_pct: Number(pct), sustain_minutes: s?.sustain_minutes ?? 5, ideal_by_product: s?.ideal_by_product ?? {} }), "Settings saved.");
          }}>
            <p className="text-sm text-ink-muted">{data.end_rule}</p>
            <Field label="Connection"><Select value={connection} onChange={(e) => setConnection(e.target.value)}>
              <option value="">None</option>{data.connections.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}</Select></Field>
            <datalist id="changeover-tags">{addresses.map((a) => <option key={a} value={a} />)}</datalist>
            <Field label="Product or recipe tag"><Input list="changeover-tags" value={product} maxLength={500} onChange={(e) => setProduct(e.target.value)} /></Field>
            <Field label="Good-parts counter tag"><Input list="changeover-tags" value={count} maxLength={500} onChange={(e) => setCount(e.target.value)} /></Field>
            <Field label="Ideal rate (parts per minute)"><Input type="number" min="0" step="any" required value={rate} onChange={(e) => setRate(e.target.value)} /></Field>
            <Field label="At rate from (% of ideal)"><Input type="number" min="1" max="100" required value={pct} onChange={(e) => setPct(e.target.value)} /></Field>
            <Button type="submit" variant="primary">Save settings</Button>
          </form>
          <form className="space-y-3" aria-label="Standard steps" onSubmit={(e) => {
            e.preventDefault();
            void run(() => changeovers.saveTemplate(lineId, { from_product: from.trim(), to_product: to.trim(), planned_minutes: planned ? Number(planned) : null, steps: parsed.steps }), "Steps saved.");
          }}>
            <p className="text-sm text-ink-muted">Leave both products empty for the line&apos;s default steps. Internal steps need the machine stopped; external ones do not.</p>
            <Field label="From product"><Input value={from} maxLength={120} onChange={(e) => setFrom(e.target.value)} /></Field>
            <Field label="To product"><Input value={to} maxLength={120} onChange={(e) => setTo(e.target.value)} /></Field>
            <Field label="Planned minutes"><Input type="number" min="0" step="any" value={planned} onChange={(e) => setPlanned(e.target.value)} /></Field>
            <Field label="Steps, one per line: name | internal or external | target minutes"><textarea className={AREA} rows={6} value={text} onChange={(e) => setText(e.target.value)} /></Field>
            {parsed.error && <p role="alert" className="text-sm text-danger">{parsed.error}</p>}
            <Button type="submit" variant="primary" disabled={!!parsed.error}>Save steps</Button>
          </form>
          {error != null && <ErrorNotice error={error} />}
          <p role="status" className="text-sm text-ink">{msg}</p>
        </div>
      </details>
    </Card>
  );
}

export function ChangeoverPage({ lineId }: { lineId: string }) {
  const res = useLoad(() => changeovers.overview(lineId), [lineId]);
  const [picked, setPicked] = useState("");
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading changeovers" />;
  const data = res.data;
  const pair = data.pairs.find((p) => pairKey(p) === picked) ?? data.pairs[0];
  const weeks = data.weekly as unknown as Week[];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <ButtonLink href={`/floor/changeover?l=${encodeURIComponent(lineId)}`} variant="primary">Run a changeover on the floor</ButtonLink>
        <span className="text-sm text-ink-muted">Last {data.days} days. {data.end_rule}</span>
      </div>
      <RawKeptNote lineId={lineId} />
      {data.log.length === 0 ? <EmptyState title="No changeovers found yet" body="Set the product tag, counter and ideal rate below, give stops a changeover reason, or run one on the floor." /> : (
        <>
          <Card aria-label="Changeover minutes per week">
            <CardHeader title="Changeover minutes per week" />
            <Bars label="Weekly changeover minutes" items={weeks.slice(-10).map((w) => ({ key: w.week, name: w.week.slice(5), value: w.total_minutes, text: `${w.total_minutes} min, ${w.count}×` }))} />
          </Card>
          <div role="group" aria-label="Product pair" className="flex flex-wrap gap-2">
            {data.pairs.map((p) => (
              <button key={pairKey(p)} type="button" aria-pressed={p === pair} onClick={() => setPicked(pairKey(p))}
                className={cx("min-h-11 rounded-md border px-3 py-2 text-sm font-medium", p === pair ? "border-accent bg-accent-soft text-ink" : "border-line-strong bg-surface text-ink-muted")}>
                {pairLabel(p)} ({p.count})
              </button>
            ))}
          </div>
          {pair && <PairView lineId={lineId} data={data} pair={pair} onChange={res.reload} />}
          {data.projects.length > 0 && (
            <Card aria-label="SMED projects">
              <CardHeader title="SMED projects: did they work?" subtitle="Median changeover before the project closed against after. Working means 20% shorter or better." />
              <ul className="divide-y divide-line">
                {data.projects.map((p) => (
                  <li key={p.id} className="space-y-1 px-4 py-3 text-sm" data-testid="smed-project">
                    <Link className="font-medium text-accent-strong underline" href={`/lines/${encodeURIComponent(lineId)}/projects/${encodeURIComponent(p.id)}`}>{p.title}</Link>
                    <p>{p.check ? <><Badge tone={CHECK_TONE[String(p.check.state)]}>{String(p.check.state).replace(/_/g, " ")}</Badge> {String(p.check.text)}</> : "Checked when the project is marked done."}</p>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card aria-label="Changeover log">
            <CardHeader title="Changeover log" subtitle="Newest first. Open one for its steps, crew and notes." />
            <ul className="divide-y divide-line">
              {data.log.slice(0, 50).map((e) => <LogRow key={e.key} lineId={lineId} e={e} onChange={res.reload} />)}
            </ul>
          </Card>
        </>
      )}
      <Setup lineId={lineId} data={data} onChange={res.reload} />
    </div>
  );
}
