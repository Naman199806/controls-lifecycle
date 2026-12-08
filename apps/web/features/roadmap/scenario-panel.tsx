"use client";
/** One scenario: headline numbers, risk and spend charts, the year table, what is not funded, the AI summary
 *  (labelled, cited), the decision (who, when, why) and the board exports. Plus the scenario form and compare. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select, Stat, Table, Td, Th, cx } from "@/components/ui/primitives";
import { createScenario, decideScenario, downloadScenario, summarizeScenario, updateScenario, ROADMAP_USES_API } from "./api";
import { RiskChart, SpendChart } from "./charts";
import { decisionActions, formatMoney, formatRange, riskDropText, scenarioBody } from "./logic";
import type { CompareResult, Package, Scenario, ScenarioStatus } from "./types";

const STATUS_TONE: Record<ScenarioStatus, "success" | "danger" | "neutral"> = { approved: "success", rejected: "danger", draft: "neutral" };
const STATUS_TEXT: Record<ScenarioStatus, string> = { approved: "Approved", rejected: "Rejected", draft: "Draft" };

export function StatusBadge({ status }: { status: ScenarioStatus }) {
  return <Badge tone={STATUS_TONE[status]}>{STATUS_TEXT[status]}</Badge>;
}

function Decide({ scenario, onChange }: { scenario: Scenario; onChange: (s: Scenario) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const last = scenario.approvals?.[scenario.approvals.length - 1];
  return (
    <div className="space-y-2">
      {last && (
        <p className="text-xs text-ink-muted">Last decision: {last.decision} on {last.decided_at.slice(0, 10)}{last.note ? `: ${last.note}` : ""}</p>
      )}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <Field label="Note for the record"><Input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)}
          placeholder={scenario.status === "draft" ? "Capex board, Dec 2026" : "Why it goes back to draft"} /></Field>
        <div className="flex flex-wrap gap-2">
          {decisionActions(scenario.status).map((a) => (
            <Button key={a.decision} variant={a.variant} disabled={busy || (a.needsNote && !note.trim())}
              title={a.needsNote && !note.trim() ? "Add a note first" : undefined}
              onClick={async () => {
                setBusy(true); setError(null);
                try { onChange(await decideScenario(scenario.id, a.decision, note.trim())); setNote(""); }
                catch (e) { setError(e); } finally { setBusy(false); }
              }}>{a.label}</Button>
          ))}
        </div>
      </div>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

function Summary({ scenario, onChange }: { scenario: Scenario; onChange: (s: Scenario) => void }) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  return (
    <div className="space-y-2">
      {scenario.summary ? (
        <div className="rounded-md border border-line bg-surface-sunken px-3 py-2">
          <div className="mb-1"><Badge tone="info">{scenario.summary_label}</Badge></div>
          <p className="text-sm text-ink">{scenario.summary}</p>
          {scenario.summary_cites.length > 0 && (
            <details className="mt-1 text-xs text-ink-muted"><summary className="cursor-pointer">Numbers it cites ({scenario.summary_cites.length})</summary>
              <ul className="mt-1 space-y-0.5">{scenario.summary_cites.map((c) => <li key={c.id}><span className="font-mono">{c.id}</span> {c.label}: <span className="tabular-nums">{c.value}</span></li>)}</ul>
            </details>
          )}
        </div>
      ) : <p className="text-sm text-ink-muted">No executive summary yet. AI writes one paragraph from the plan&apos;s numbers; a paragraph with a number it cannot cite is dropped.</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={busy} onClick={async () => {
          setBusy(true); setError(null); setNotice(null);
          try {
            const r = await summarizeScenario(scenario.id);
            onChange(r.scenario);
            if (r.ai_status !== "ok") setNotice(r.message ?? "No summary written.");
          } catch (e) { setError(e); } finally { setBusy(false); }
        }}>{busy ? "Writing…" : scenario.summary ? "Rewrite summary" : "Write executive summary"}</Button>
        {notice && <span role="status" className="text-xs text-ink-muted">{notice}</span>}
      </div>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

function Exports({ scenario }: { scenario: Scenario }) {
  const [busy, setBusy] = useState<"pdf" | "xlsx" | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function run(f: "pdf" | "xlsx") {
    setBusy(f); setError(null);
    try { await downloadScenario(scenario.id, f); } catch (e) { setError(e); } finally { setBusy(null); }
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Board pack">
        <Button disabled={busy != null} onClick={() => void run("pdf")}>{busy === "pdf" ? "Preparing PDF…" : "Download one-page PDF"}</Button>
        <Button disabled={busy != null} onClick={() => void run("xlsx")}>{busy === "xlsx" ? "Preparing Excel…" : "Download Excel"}</Button>
      </div>
      {!ROADMAP_USES_API && <p className="text-xs text-ink-faint">Sample data: files are made by the API.</p>}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

export function ScenarioView({ scenario, packages, onChange }: { scenario: Scenario; packages: Package[];
  onChange: (s: Scenario) => void }) {
  const p = scenario.plan;
  const labels = new Map(packages.map((x) => [x.key, x.label]));
  const lastYear = p.years[p.years.length - 1]?.year;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Risk now → end of plan" tone="accent" value={`${p.risk_now} → ${p.risk_end}`} hint={riskDropText(p)} />
        <Stat label="Total spend (est.)" value={formatRange(p.total_spend)} hint="Low to high, plant currency" />
        <Stat label="Packages funded" value={p.scheduled.length} hint={`${p.unfunded.length} not funded · ${p.needs_estimate.length} need a cost`} />
        <Stat label="Plan years" value={`${p.start_year}–${lastYear ?? p.start_year}`} hint={scenario.inputs.carry_over ? "Unspent budget carries over" : "Unspent budget does not carry over"} />
      </div>
      {scenario.stale && <p role="status" className="rounded-md border border-line bg-info-soft px-3 py-2 text-sm text-info">The line&apos;s data changed since this {scenario.status} plan was saved; the {scenario.status === "draft" ? "plan below is recomputed" : "saved plan is shown as decided"}.</p>}
      {scenario.warnings.map((w) => <p key={w} className="text-sm text-ink-muted">{w}</p>)}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card><CardHeader title="Risk over the plan" subtitle="Line risk points (rules.risk) now and at each year end" />
          <div className="px-4 py-3"><RiskChart points={p.risk_curve.map((r) => ({ label: r.label, risk: r.risk }))} /></div></Card>
        <Card><CardHeader title="Spend by year" subtitle="High end of the funded packages; dashed line is the budget cap" />
          <div className="px-4 py-3"><SpendChart years={p.years.map((y) => ({ year: y.year, spend: y.spend.high ?? 0, budget: y.budget, over: y.over_budget }))} /></div></Card>
      </div>
      <Table>
        <thead><tr><Th>Year</Th><Th className="text-right">Budget cap</Th><Th className="text-right">Spend (est.)</Th><Th className="text-right">Risk at year end</Th><Th>Packages</Th></tr></thead>
        <tbody>
          {p.years.map((y) => (
            <tr key={y.year}>
              <Td className="tabular-nums">{y.year}</Td>
              <Td className="text-right tabular-nums">{formatMoney(y.budget)}{scenario.inputs.carry_over && y.available !== y.budget ? ` (${formatMoney(y.available)} with carry-over)` : ""}</Td>
              <Td className={cx("text-right tabular-nums", y.over_budget && "text-danger")}>{formatRange(y.spend)}{y.over_budget ? " · over cap" : ""}</Td>
              <Td className="text-right tabular-nums">{y.risk_end}</Td>
              <Td className="text-xs">{y.packages.length ? y.packages.map((k) => <a key={k} href={`#${k}`} className="block text-ink underline-offset-2 hover:underline">{labels.get(k) ?? k}</a>) : <span className="text-ink-faint">None</span>}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      {(p.unfunded.length > 0 || p.needs_estimate.length > 0) && (
        <ul className="space-y-1 text-sm">
          {[...p.unfunded, ...p.needs_estimate].map((u) => (
            <li key={u.key} className="flex flex-wrap gap-2"><a href={`#${u.key}`} className="font-medium text-ink underline-offset-2 hover:underline">{u.label}</a><span className="text-ink-muted">{u.reason}</span></li>
          ))}
        </ul>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card><CardHeader title="Executive summary" subtitle="AI explains; the numbers and the order come from the rules" />
          <div className="px-4 py-3"><Summary scenario={scenario} onChange={onChange} /></div></Card>
        <Card><CardHeader title="Decision and board pack" subtitle={<>Status: <StatusBadge status={scenario.status} /></>} />
          <div className="space-y-4 px-4 py-3"><Decide scenario={scenario} onChange={onChange} /><Exports scenario={scenario} /></div></Card>
      </div>
      <details className="rounded-lg border border-line bg-surface px-4 py-3 text-sm">
        <summary className="cursor-pointer font-medium text-ink">Assumptions and sources ({p.assumptions.length})</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-ink-muted">{p.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        <p className="mt-2 text-xs text-ink-faint">{p.source} Calculator {p.calculator_version}.</p>
      </details>
    </div>
  );
}

export function ScenarioForm({ lineId, packages, startYear, initial, onSaved, onCancel }: { lineId: string; packages: Package[];
  startYear: number; initial?: Scenario | null; onSaved: (s: Scenario) => void; onCancel?: () => void }) {
  const [name, setName] = useState(initial?.name ?? "");
  const [start, setStart] = useState(initial?.inputs.start_year ?? startYear);
  const [years, setYears] = useState(initial?.inputs.years ?? 3);
  const b = initial?.inputs.budgets;
  const [budgets, setBudgets] = useState(b ? (b.every((x) => x === b[0]) ? String(b[0]) : b.join(", ")) : "");
  const [mustDo, setMustDo] = useState<string[]>(initial?.inputs.must_do ?? []);
  const [excluded, setExcluded] = useState<string[]>(initial?.inputs.excluded ?? []);
  const [carry, setCarry] = useState(initial?.inputs.carry_over ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save() {
    setError(null);
    const out = scenarioBody({ name, startYear: start, years, budgets, mustDo, excluded, carryOver: carry });
    if ("error" in out) { setError(new Error(out.error)); return; }
    setBusy(true);
    try { onSaved(initial ? await updateScenario(initial.id, out.body) : await createScenario(lineId, out.body)); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  const toggle = (list: string[], set: (x: string[]) => void, k: string) => set(list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);

  return (
    <form className="space-y-3 px-4 py-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Scenario name"><Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder="Steady 30k a year" /></Field>
        <Field label="First year"><Input type="number" inputMode="numeric" className="tabular-nums" value={start} onChange={(e) => setStart(Number(e.target.value))} /></Field>
        <Field label="Years"><Select value={years} onChange={(e) => setYears(Number(e.target.value))}>
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => <option key={n} value={n}>{n}</option>)}</Select></Field>
        <Field label="Budget cap per year" hint="One number for every year, or one per year: 60000, 40000, 10000">
          <Input inputMode="decimal" className="tabular-nums" value={budgets} onChange={(e) => setBudgets(e.target.value)} /></Field>
      </div>
      {packages.length > 0 && (
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Packages: must do, or leave out</legend>
          <ul className="divide-y divide-line rounded-md border border-line">
            {packages.map((p) => (
              <li key={p.key} className="flex flex-col gap-1 px-3 py-2 text-sm sm:flex-row sm:items-center sm:justify-between">
                <span className="min-w-0 text-ink">{p.label}</span>
                <span className="flex gap-4">
                  <label className="inline-flex min-h-10 items-center gap-2 text-xs"><input type="checkbox" checked={mustDo.includes(p.key)} onChange={() => toggle(mustDo, setMustDo, p.key)} />Must do</label>
                  <label className="inline-flex min-h-10 items-center gap-2 text-xs"><input type="checkbox" checked={excluded.includes(p.key)} onChange={() => toggle(excluded, setExcluded, p.key)} />Leave out</label>
                </span>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      <label className="inline-flex min-h-10 items-center gap-2 text-sm"><input type="checkbox" checked={carry} onChange={(e) => setCarry(e.target.checked)} />Carry unspent budget to the next year</label>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{busy ? "Planning…" : initial ? "Save and re-plan" : "Plan this scenario"}</Button>
        {onCancel && <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>}
      </div>
      <p className="text-xs text-ink-faint">The planner puts must-do packages first, then ranks the rest by risk removed per unit of cost and fits each into the earliest year whose cap still holds its high-end cost.</p>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

export function CompareTable({ result }: { result: CompareResult }) {
  return (
    <Table>
      <thead><tr><Th>Scenario</Th><Th className="text-right">Spend (est.)</Th><Th className="text-right">Risk now → end</Th><Th className="text-right">Points removed</Th><Th className="text-right">Funded</Th><Th className="text-right">Not funded</Th><Th>Years</Th></tr></thead>
      <tbody>
        {result.rows.map((r) => (
          <tr key={r.name}>
            <Td className="font-medium">{r.name}</Td>
            <Td className="text-right tabular-nums">{formatRange(r.total_spend)}</Td>
            <Td className="text-right tabular-nums">{r.risk_now} → {r.risk_end}</Td>
            <Td className="text-right tabular-nums">{r.risk_reduction}</Td>
            <Td className="text-right tabular-nums">{r.funded}</Td>
            <Td className="text-right tabular-nums">{r.unfunded + r.needs_estimate}</Td>
            <Td className="tabular-nums">{r.first_year}–{r.last_year}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
