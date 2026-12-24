"use client";
/** Settings › AI usage (brief 130): what AI costs this company this month, per line and per feature, how often the
 *  cache answered, how fast real model calls are, and the monthly budget. Numbers come from the server. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { clearAiBudget, getAiUsage, saveAiBudget } from "./api";
import { BUDGET_LABEL, BUDGET_TONE, barWidth, featureLabel, monthLabel, ms, parseCap, pct, usd } from "./logic";
import type { AiBudget, AiUsage, UsageGroup } from "./types";
import { Needs } from "@/features/write-access/needs";

function BudgetCard({ budget, onChanged }: { budget: AiBudget; onChanged: () => void }) {
  const [cap, setCap] = useState(budget.monthly_cap_usd == null ? "" : String(budget.monthly_cap_usd));
  const [alert, setAlert] = useState(String(budget.alert_at_pct));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const capValue = parseCap(cap);
  const alertValue = Number(alert);
  const alertOk = Number.isInteger(alertValue) && alertValue >= 1 && alertValue <= 100;

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try { await fn(); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Monthly budget" subtitle={`Calendar month, UTC · ${monthLabel(budget.month)}`}
        actions={<Badge tone={BUDGET_TONE[budget.state]}>{BUDGET_LABEL[budget.state]}</Badge>} />
      <div className="space-y-4 px-4 py-3">
        <div>
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="text-ink">{usd(budget.spent_usd)} spent{budget.monthly_cap_usd != null && <> of {usd(budget.monthly_cap_usd)}</>}</span>
            <span className="tabular-nums text-ink-muted">{budget.pct == null ? "no cap" : `${Math.round(budget.pct)}%`}</span>
          </div>
          <div className="mt-1.5 h-2 rounded-full bg-surface-sunken" role="img" aria-label={budget.pct == null ? "No budget cap set" : `${Math.round(budget.pct)} percent of the budget used`}>
            <div className={budget.state === "exhausted" ? "h-2 rounded-full bg-danger" : "h-2 rounded-full bg-accent"} style={{ width: `${barWidth(budget.pct)}%` }} />
          </div>
          <p className="mt-2 text-sm text-ink-muted">{budget.message}</p>
        </div>
        <Needs action="company.settings" block><form className="grid grid-cols-1 items-end gap-3 sm:grid-cols-[1fr_1fr_auto_auto]"
          onSubmit={(e) => { e.preventDefault(); if (capValue != null && alertOk) void run(() => saveAiBudget(capValue, alertValue)); }}>
          <Field label="Monthly cap (USD)" hint={cap && capValue == null ? "Enter dollars, for example 250 or 250.50" : undefined}>
            <Input inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value)} placeholder="No cap" />
          </Field>
          <Field label="Warn at (% of cap)" hint={!alertOk ? "Whole number from 1 to 100" : undefined}>
            <Input inputMode="numeric" value={alert} onChange={(e) => setAlert(e.target.value)} />
          </Field>
          <Button type="submit" variant="primary" disabled={busy || capValue == null || !alertOk}>Save budget</Button>
          <Button type="button" disabled={busy || budget.monthly_cap_usd == null} onClick={() => void run(clearAiBudget)}>Remove cap</Button>
        </form></Needs>
        {error != null && <ErrorNotice error={error} />}
        <p className="text-xs text-ink-faint">When the cap is reached, AI features show matching search results with citations and no AI-written text. Answers already in the cache are still served. The rest of the app keeps working.</p>
      </div>
    </Card>
  );
}

function GroupRows({ g }: { g: UsageGroup }) {
  return (
    <>
      <Td className="text-right tabular-nums">{g.calls.toLocaleString("en-US")}</Td>
      <Td className="text-right tabular-nums">{pct(g.cache_hit_rate)}</Td>
      <Td className="text-right tabular-nums">{ms(g.p50_ms)}</Td>
      <Td className="text-right tabular-nums">{ms(g.p95_ms)}</Td>
      <Td className="text-right font-medium tabular-nums">{usd(g.cost_usd)}</Td>
    </>
  );
}

const HEAD = ["Answers", "Cache hits", "p50", "p95", "Est. cost"];

function Breakdown({ title, subtitle, first, rows }: { title: string; subtitle: string; first: string; rows: { key: string; label: string; g: UsageGroup }[] }) {
  return (
    <Card>
      <CardHeader title={title} subtitle={subtitle} />
      <div className="px-4 pb-4">
        {rows.length === 0 ? <EmptyState title="Nothing yet this month" body="Usage appears here as soon as AI answers a question." /> : (
          <Table>
            <thead><tr><Th>{first}</Th>{HEAD.map((h) => <Th key={h} className="text-right">{h}</Th>)}</tr></thead>
            <tbody>{rows.map((r) => <tr key={r.key}><Td>{r.label}</Td><GroupRows g={r.g} /></tr>)}</tbody>
          </Table>
        )}
      </div>
    </Card>
  );
}

export function AiUsageView({ u, onChanged }: { u: AiUsage; onChanged: () => void }) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Estimated cost" value={usd(u.cost_usd)} hint={monthLabel(u.month)} tone="accent" />
        <Stat label="Answered from cache" value={pct(u.cache_hit_rate)} hint={`${u.cache_hits.toLocaleString("en-US")} free answers`} />
        <Stat label="Model latency p50 / p95" value={`${ms(u.p50_ms)} / ${ms(u.p95_ms)}`} hint="real model calls only" />
        <Stat label="Sources only (budget)" value={u.fallbacks.toLocaleString("en-US")} hint="answers shown without AI text" tone={u.fallbacks ? "danger" : undefined} />
      </div>
      <BudgetCard key={`${u.budget.monthly_cap_usd}-${u.budget.alert_at_pct}`} budget={u.budget} onChanged={onChanged} />
      <Breakdown title="Cost per line" subtitle="Usage tied to a line; the rest is listed as not tied to a line" first="Line"
        rows={u.by_line.map((l) => ({ key: l.line_id ?? "none", label: l.name ?? "Not tied to a line", g: l }))} />
      <Breakdown title="Cost per feature" subtitle="Small model for classification and drafting, larger model only where a feature needs it" first="Feature"
        rows={u.by_feature.map((f) => ({ key: f.feature, label: featureLabel(f.feature), g: f }))} />
      <p className="text-xs text-ink-faint">{u.note}</p>
    </div>
  );
}

export function AiUsagePanel() {
  const usage = useLoad(() => getAiUsage(), []);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ink">AI usage and budget</h2>
          <p className="mt-0.5 text-sm text-ink-muted">What AI costs this company, how often a repeat question was free, and the monthly cap.</p>
        </div>
        {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
      </div>
      {usage.error != null ? <ErrorNotice error={usage.error} /> : !usage.data ? <SkeletonRows rows={6} label="Loading AI usage" /> : (
        <AiUsageView u={usage.data} onChanged={usage.reload} />
      )}
    </div>
  );
}
