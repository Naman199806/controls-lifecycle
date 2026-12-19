"use client";
/** Line › Engineering › DOE (brief 106): create a two-level study, get the design and the randomised run sheet,
 *  enter results, see effects, interactions, the Pareto and the recommended setting with the statistics shown.
 *  Every number comes from rules.doe on the API (Rule verdict); nothing here is estimated by AI. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createDoe, download, getDoe, listDoes, saveResults } from "./api";
import type { LineCtx } from "./engineering-shell";
import { effectBars, fmtDate, fmtNum, fmtP, parseNumbers, resultsComplete, sortedRuns } from "./logic";
import type { Analysis, DoeStudy, Factor, Goal, ResponseDef, Results } from "./types";
import { openCreated } from "@/lib/open-created";
import { NamedTable } from "@/components/ui/named-table";

const FRACTIONS: Record<number, number[]> = { 1: [0], 2: [0], 3: [0, 1], 4: [0, 1], 5: [0, 1, 2], 6: [0, 1, 2, 3], 7: [0, 1, 2, 3, 4] };

export function DoeListView({ ctx }: { ctx: LineCtx }) {
  const list = useLoad(() => listDoes(ctx.line.id), [ctx.line.id]);
  const [creating, setCreating] = useState(false);
  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader title="Designed experiments" subtitle="Two-level full and fractional factorials, up to 7 factors. Run order randomised with a recorded seed."
          actions={<Button variant="primary" size="sm" onClick={() => setCreating((v) => !v)}>{creating ? "Close" : "New study"}</Button>} />
        {creating && <DoeCreate ctx={ctx} />}
      </Card>
      {list.error != null ? <ErrorNotice error={list.error} />
        : !list.data ? <SkeletonRows rows={4} label="Loading studies" />
        : list.data.length === 0 ? <EmptyState title="No studies yet" body="Set up a study to find the settings that matter: name the factors and their low and high levels, and what you measure." />
        : (
          <Table>
            <thead><tr><Th>Study</Th><Th>Machine</Th><Th>Design</Th><Th>Status</Th><Th>Updated</Th></tr></thead>
            <tbody>
              {list.data.map((d) => (
                <tr key={d.id} className="hover:bg-surface-sunken">
                  <Td><Link className="font-medium hover:underline" href={`/lines/${encodeURIComponent(ctx.line.id)}/engineering/doe/${encodeURIComponent(d.id)}`}>{d.title}</Link></Td>
                  <Td className="text-ink-muted">{d.machine_name ?? "—"}</Td>
                  <Td className="tabular-nums">{designName(d)}</Td>
                  <Td><Badge tone={d.status === "analysed" ? "success" : d.status === "running" ? "info" : "neutral"}>{d.status}</Badge></Td>
                  <Td className="text-ink-muted">{fmtDate(d.updated_at)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
    </div>
  );
}

function designName(d: DoeStudy) {
  const k = d.factors.length;
  return `2^${k}${d.design.fraction ? `-${d.design.fraction}` : ""} · ${d.design.runs_count} runs${d.design.resolution ? ` · res ${["", "I", "II", "III", "IV", "V", "VI", "VII"][d.design.resolution]}` : ""}`;
}

function DoeCreate({ ctx }: { ctx: LineCtx }) {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [machineId, setMachineId] = useState("");
  const [factors, setFactors] = useState<Factor[]>([{ name: "", low: 0, high: 1, unit: "" }, { name: "", low: 0, high: 1, unit: "" }]);
  const [resp, setResp] = useState<ResponseDef>({ name: "", unit: "", goal: "maximize", target: null });
  const [fraction, setFraction] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const setF = (i: number, p: Partial<Factor>) => setFactors(factors.map((f, j) => (j === i ? { ...f, ...p } : f)));
  const k = factors.length;
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const d = await createDoe(ctx.line.id, { title: title.trim(), machineId: machineId || null, factors, responses: [resp], fraction });
      openCreated(`/lines/${encodeURIComponent(ctx.line.id)}/engineering/doe/${encodeURIComponent(d.id)}`);
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="grid gap-3 px-4 py-3">
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Title"><Input required value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Cap torque consistency" /></Field>
        <Field label="Machine" hint="Links the study to its process parameters"><Select value={machineId} onChange={(e) => setMachineId(e.target.value)}><option value="">None</option>{ctx.machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select></Field>
        <Field label="Design">
          <Select value={fraction} onChange={(e) => setFraction(Number(e.target.value))}>
            {(FRACTIONS[k] ?? [0]).map((p) => <option key={p} value={p}>{p === 0 ? `Full factorial (${2 ** k} runs)` : `1/${2 ** p} fraction (${2 ** (k - p)} runs)`}</option>)}
          </Select>
        </Field>
      </div>
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-xs font-medium text-ink">Factors (low and high level)</legend>
        {factors.map((f, i) => (
          <div key={i} className="grid grid-cols-[1fr_6rem_6rem_5rem_auto] gap-2">
            <Input aria-label={`Factor ${i + 1} name`} required value={f.name} onChange={(e) => setF(i, { name: e.target.value })} placeholder={`Factor ${i + 1}`} />
            <Input aria-label={`Factor ${i + 1} low`} type="number" step="any" required value={f.low} onChange={(e) => setF(i, { low: Number(e.target.value) })} />
            <Input aria-label={`Factor ${i + 1} high`} type="number" step="any" required value={f.high} onChange={(e) => setF(i, { high: Number(e.target.value) })} />
            <Input aria-label={`Factor ${i + 1} unit`} value={f.unit} onChange={(e) => setF(i, { unit: e.target.value })} placeholder="unit" />
            <Button variant="ghost" disabled={k <= 1} aria-label={`Remove factor ${i + 1}`} onClick={() => { setFactors(factors.filter((_, j) => j !== i)); setFraction(0); }}>✕</Button>
          </div>
        ))}
        <div><Button size="sm" disabled={k >= 7} onClick={() => { setFactors([...factors, { name: "", low: 0, high: 1, unit: "" }]); setFraction(0); }}>Add factor</Button></div>
      </fieldset>
      <div className="grid gap-3 md:grid-cols-4">
        <Field label="Response (what you measure)"><Input required value={resp.name} onChange={(e) => setResp({ ...resp, name: e.target.value })} placeholder="Torque Cpk" /></Field>
        <Field label="Unit"><Input value={resp.unit} onChange={(e) => setResp({ ...resp, unit: e.target.value })} /></Field>
        <Field label="Goal"><Select value={resp.goal} onChange={(e) => setResp({ ...resp, goal: e.target.value as Goal })}><option value="maximize">Maximise</option><option value="minimize">Minimise</option><option value="target">Hit a target</option></Select></Field>
        {resp.goal === "target" && <Field label="Target"><Input type="number" step="any" required value={resp.target ?? ""} onChange={(e) => setResp({ ...resp, target: e.target.value === "" ? null : Number(e.target.value) })} /></Field>}
      </div>
      <div><Button type="submit" variant="primary" disabled={busy}>Create design</Button></div>
      {err != null && <ErrorNotice error={err} />}
    </form>
  );
}

export function DoeView({ id }: { id: string }) {
  const d = useLoad(() => getDoe(id), [id]);
  const [draft, setDraft] = useState<Record<string, Record<string, string>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  if (d.error != null) return <ErrorNotice error={d.error} />;
  if (!d.data) return <SkeletonRows rows={8} label="Loading study" />;
  const s = d.data;
  const runs = sortedRuns(s);
  const done = resultsComplete(s);
  const val = (r: string, std: number) => draft?.[r]?.[String(std)] ?? (s.results[r]?.[String(std)] ?? []).filter((v) => v != null).join(", ");
  const setVal = (r: string, std: number, v: string) => setDraft({ ...(draft ?? {}), [r]: { ...(draft?.[r] ?? {}), [String(std)]: v } });
  const bad = draft ? Object.values(draft).some((by) => Object.values(by).some((v) => parseNumbers(v) === null)) : false;
  async function save() {
    const results: Results = structuredClone(s.results);
    for (const [r, by] of Object.entries(draft ?? {})) {
      results[r] = results[r] ?? {};
      for (const [std, v] of Object.entries(by)) results[r][std] = parseNumbers(v) ?? [];
    }
    setBusy(true); setErr(null);
    try { await saveResults(s.id, results); setDraft(null); d.reload(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  async function dl(path: string) { setErr(null); try { await download(path); } catch (x) { setErr(x); } }
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Design" value={designName(s).split(" · ")[0]} hint={s.design.generators.length ? s.design.generators.join(", ") : "Full factorial"} />
        <Stat label="Runs" value={s.design.runs_count} hint={`Run order seed ${s.design.seed}`} />
        <Stat label="Resolution" value={s.design.resolution ?? "Full"} hint={s.design.resolution && s.design.resolution <= 3 ? "Main effects aliased with 2-factor interactions" : undefined} />
        <Stat label="Results entered" value={s.responses.map((r) => `${done[r.name].filled}/${done[r.name].total}`).join(" · ")} />
      </div>
      <Card>
        <CardHeader title="Run sheet" subtitle="Run in this order. Enter each result; several values separated by commas are replicates (every run needs the same number)." />
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
          <Button size="sm" onClick={() => dl(s.runsheet_path)}>Export XLSX</Button>
          <Button size="sm" onClick={() => dl(s.pdf_path)}>PDF summary</Button>
          {s.process_href && <Link href={s.process_href} className="text-sm text-info underline underline-offset-2">Process parameters</Link>}
        </div>
        <div className="overflow-x-auto">
          <NamedTable className="w-full border-collapse text-sm">
            <thead><tr><Th>Run</Th><Th>Std</Th>{s.factors.map((f, i) => <Th key={f.name}>{s.design.letters[i]} · {f.name}{f.unit ? ` (${f.unit})` : ""}</Th>)}{s.responses.map((r) => <Th key={r.name}>{r.name}{r.unit ? ` (${r.unit})` : ""}</Th>)}</tr></thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.std_order}>
                  <Td className="tabular-nums font-medium">{run.run_order}</Td>
                  <Td className="tabular-nums text-ink-muted">{run.std_order}</Td>
                  {s.factors.map((f, i) => (
                    <Td key={f.name} className={cx("tabular-nums", run.coded[i] === 1 ? "font-medium text-ink" : "text-ink-muted")}>{fmtNum(run.actual[f.name])} <span className="text-xs text-ink-faint">{run.coded[i] === 1 ? "+" : "−"}</span></Td>
                  ))}
                  {s.responses.map((r) => {
                    const v = val(r.name, run.std_order);
                    return (
                      <Td key={r.name} className="p-1">
                        <input aria-label={`${r.name} for run ${run.run_order}`} value={v} onChange={(e) => setVal(r.name, run.std_order, e.target.value)} inputMode="decimal"
                          aria-invalid={parseNumbers(v) === null} className="h-9 w-28 rounded border border-line bg-surface px-2 tabular-nums focus:border-accent focus:outline-none aria-invalid:border-danger" />
                      </Td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </NamedTable>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-line px-4 py-3">
          <Button variant="primary" disabled={!draft || bad || busy} onClick={save}>Save and analyse</Button>
          {draft && <Button variant="ghost" onClick={() => setDraft(null)}>Discard</Button>}
          {bad && <span className="self-center text-sm text-danger">Only numbers, separated by commas.</span>}
        </div>
        {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
      </Card>
      {s.responses.map((r) => s.analysis[r.name] ? <AnalysisCard key={r.name} response={r} a={s.analysis[r.name]} />
        : s.analysis_errors[r.name] ? <Card key={r.name}><CardHeader title={`${r.name}: not analysed yet`} subtitle={s.analysis_errors[r.name]} /></Card> : null)}
    </div>
  );
}

function AnalysisCard({ response, a }: { response: ResponseDef; a: Analysis }) {
  const bars = effectBars(a.pareto);
  const rec = a.recommended;
  return (
    <Card>
      <CardHeader title={`${response.name}: effects`}
        subtitle={`Rule verdict · rules.doe ${a.policy_version} · ${a.method === "anova" ? `ANOVA on ${a.replicates} replicates (error df ${a.error_df})` : a.method === "lenth" ? `Lenth PSE ${fmtNum(a.pse)}, margin of error ${fmtNum(a.margin_of_error)}` : "no significance test"} · alpha ${a.alpha}`} />
      <div className="grid gap-4 px-4 py-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div>
          <h3 className="mb-2 text-sm font-semibold">Pareto of effects</h3>
          <ul className="grid gap-1.5" aria-label="Pareto of effects">
            {bars.map((b) => (
              <li key={b.term} className="grid grid-cols-[9rem_1fr_4rem] items-center gap-2 text-xs">
                <span className="truncate" title={b.label}>{b.label}</span>
                <span className="h-4 rounded-sm bg-surface-sunken">
                  <span className={cx("block h-4 rounded-sm", b.significant ? "bg-accent" : "bg-line-strong")} style={{ width: `${b.width}%` }} />
                </span>
                <span className="tabular-nums text-right">{fmtNum(b.abs_effect)}{b.significant ? " *" : ""}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-ink-muted">* significant at alpha {a.alpha}. Bars are |effect|; amber bars are active.</p>
        </div>
        <div className={cx("rounded-md border px-3 py-3", rec.supported ? "border-accent/40 bg-accent-soft/30" : "border-line bg-surface-sunken")}>
          <h3 className="text-sm font-semibold">Recommended setting</h3>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            {Object.entries(rec.actual).map(([k, v]) => (
              <div key={k} className="contents"><dt className="text-ink-muted">{k}</dt><dd className="tabular-nums font-medium">{fmtNum(v)}{rec.free_factors.includes(k) && <span className="ml-1 text-xs font-normal text-ink-faint">(no effect: either level)</span>}</dd></div>
            ))}
            <dt className="text-ink-muted">Predicted</dt><dd className="tabular-nums font-semibold">{fmtNum(rec.predicted)}</dd>
          </dl>
          <p className="mt-2 text-xs text-ink-muted">{rec.note}</p>
          {a.notes.map((n) => <p key={n} className="mt-1 text-xs text-ink-muted">{n}</p>)}
        </div>
      </div>
      <div className="px-4 pb-3">
        <Table className="text-xs">
          <thead><tr><Th>Term</Th><Th>Effect</Th><Th>Coefficient</Th><Th>Sum of squares</Th><Th>% contribution</Th><Th>{a.method === "anova" ? "F" : "t"}</Th><Th>p</Th><Th>Aliases</Th></tr></thead>
          <tbody>
            {a.effects.map((e) => (
              <tr key={e.term} className={e.significant ? "font-medium" : "text-ink-muted"}>
                <Td>{e.label} <span className="font-mono text-ink-faint">{e.term}</span></Td>
                <Td className="tabular-nums">{fmtNum(e.effect)}</Td><Td className="tabular-nums">{fmtNum(e.coefficient)}</Td>
                <Td className="tabular-nums">{fmtNum(e.sum_sq)}</Td><Td className="tabular-nums">{fmtNum(e.pct_contribution, 3)}</Td>
                <Td className="tabular-nums">{fmtNum(e.f_value ?? e.t_value, 3)}</Td>
                <Td className="tabular-nums">{fmtP(e.p_value)}{e.significant && <Badge tone="accent">active</Badge>}</Td>
                <Td className="font-mono">{e.aliases.join(", ") || "—"}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="mt-2 text-xs text-ink-faint">Source: {a.source}</p>
      </div>
    </Card>
  );
}
