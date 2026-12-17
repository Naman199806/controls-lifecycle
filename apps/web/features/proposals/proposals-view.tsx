"use client";
import Link from "next/link";
import { useState } from "react";
import { Button, Card, CardHeader, EmptyState, Field, Input, Select, Stat } from "@/components/ui/primitives";
import { minutesText } from "@/features/metric-source/format";
import { generateProposals } from "./api";
import { counts, formatRange, groupByLoss, matchesLoss, topOpportunity } from "./logic";
import { ProposalCard } from "./proposal-card";
import type { GenerateResult, Proposal, ValuePerMinute } from "./types";

function GenerateCard({ lineId, onDone }: { lineId: string; onDone: (r: GenerateResult) => void }) {
  const [days, setDays] = useState(14);
  const [method, setMethod] = useState<"machine" | "margin" | "flat">("machine");
  const [margin, setMargin] = useState("");
  const [units, setUnits] = useState("");
  const [rate, setRate] = useState("");
  const [labour, setLabour] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setError(null);
    let value: ValuePerMinute | null = null;
    if (method === "margin") {
      if (!(Number(margin) >= 0 && Number(units) >= 0) || margin === "" || units === "") { setError("Give the margin per unit and the units per minute"); return; }
      value = { method: "margin", margin_per_unit: Number(margin), units_per_minute: Number(units) };
    } else if (method === "flat") {
      if (rate === "" || !(Number(rate) >= 0)) { setError("Give the value per minute"); return; }
      value = { method: "flat", rate_per_minute: Number(rate) };
    }
    setBusy(true);
    try {
      onDone(await generateProposals(lineId, { days, value, labourRate: labour === "" ? 0 : Number(labour) }));
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Propose improvements"
        subtitle="AI reads the top losses with this line's work orders, parts, drift flags and manual pages, and proposes options with cited evidence. The money is calculated by fixed rules from inputs you can edit." />
      <form className="grid gap-3 px-4 py-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <Field label="Losses from">
          <Select className="h-10" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option><option value={14}>Last 14 days</option>
            <option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
          </Select>
        </Field>
        <Field label="Value of a minute">
          <Select className="h-10" value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
            <option value="machine">Machine downtime cost</option>
            <option value="margin">Margin x units per minute</option>
            <option value="flat">Flat rate per minute</option>
          </Select>
        </Field>
        {method === "margin" && <>
          <Field label="Margin per unit"><Input inputMode="decimal" className="h-10 tabular-nums" value={margin} onChange={(e) => setMargin(e.target.value)} /></Field>
          <Field label="Units per minute"><Input inputMode="decimal" className="h-10 tabular-nums" value={units} onChange={(e) => setUnits(e.target.value)} /></Field>
        </>}
        {method === "flat" && <Field label="Value per minute"><Input inputMode="decimal" className="h-10 tabular-nums" value={rate} onChange={(e) => setRate(e.target.value)} /></Field>}
        <Field label="Labour rate per hour"><Input inputMode="decimal" className="h-10 tabular-nums" value={labour} onChange={(e) => setLabour(e.target.value)} placeholder="0" /></Field>
        <div className="flex items-end sm:col-span-2 lg:col-span-4">
          <Button type="submit" variant="primary" disabled={busy}>{busy ? "Proposing…" : "Propose for top losses"}</Button>
          {error && <p role="alert" className="ml-3 text-sm text-danger">{error}</p>}
        </div>
      </form>
    </Card>
  );
}

function GenerateNotice({ r, lineId }: { r: GenerateResult; lineId: string }) {
  if (r.ai_status === "no_losses") {
    return <p className="rounded-lg border border-line bg-surface px-4 py-3 text-sm text-ink-muted">No unplanned stops in that window. <Link className="underline" href={`/lines/${encodeURIComponent(lineId)}/kpis`}>Import a downtime log</Link> first.</p>;
  }
  const dropped = r.losses.flatMap((l) => l.dropped);
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3 text-sm text-ink">
      {r.ai_status === "not_configured" ? "No AI provider is configured, so no options were proposed."
        : r.ai_status === "failed" ? "The AI did not answer for some losses; try again."
        : `${r.items.length} new draft option${r.items.length === 1 ? "" : "s"} for ${r.losses.length} loss${r.losses.length === 1 ? "" : "es"}.`}
      {dropped.length > 0 && (
        <details className="mt-1 text-ink-muted"><summary className="cursor-pointer">{dropped.length} option{dropped.length === 1 ? "" : "s"} removed by the checks</summary>
          <ul className="list-disc pl-5">{dropped.map((d) => <li key={d}>{d}</li>)}</ul></details>
      )}
    </div>
  );
}

/** Proposals page body: tiles, the generate card, then the options grouped by the loss they attack. */
export function ProposalsView({ lineId, items, onChange, onGenerated, plantId, focusLoss }: { lineId: string; items: Proposal[];
  onChange: (p: Proposal) => void; onGenerated: () => void; plantId?: string | null; focusLoss?: string | null }) {
  const [last, setLast] = useState<GenerateResult | null>(null);
  const c = counts(items);
  const top = topOpportunity(items);
  const groups = groupByLoss(items);
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Open proposals" value={c.draft + c.accepted} hint={`${c.draft} draft · ${c.accepted} accepted`} />
        <Stat label="Done" value={c.done} hint={`${c.rejected} rejected`} />
        <Stat label="Top opportunity (3-year net, est.)" tone="accent" value={top?.payback.net_3yr ? formatRange(top.payback.net_3yr) : "—"}
          hint={top ? top.title : "Enter costs to rank proposals"} />
        <Stat label="Losses covered" value={groups.length} hint="Top losses from the line's KPIs" />
      </div>
      <GenerateCard lineId={lineId} onDone={(r) => { setLast(r); onGenerated(); }} />
      {last && <GenerateNotice r={last} lineId={lineId} />}
      {groups.length === 0 ? (
        <EmptyState title="No proposals for this line yet"
          body="Import downtime from your MES on the KPI page, then propose improvements for the top losses. Each option cites its evidence and gets an estimated payback you can edit." />
      ) : groups.map((g) => (
        <section key={g.key} id={`loss-group-${g.key}`} data-focused={matchesLoss(g.key, focusLoss) || undefined}
          className={matchesLoss(g.key, focusLoss) ? "scroll-mt-24 space-y-3 rounded-lg ring-2 ring-accent ring-offset-4 ring-offset-canvas" : "space-y-3"}
          aria-labelledby={`loss-${g.key}`}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id={`loss-${g.key}`} className="text-sm font-semibold text-ink">
              Loss: {g.label}
            </h2>
            <span className="text-xs text-ink-muted tabular-nums">
              {minutesText(g.minutesPerWeek)} a week · {g.events} stop{g.events === 1 ? "" : "s"} in {g.windowDays} days
              {g.machineHref && <> · <Link className="underline-offset-2 hover:underline" href={g.machineHref}>{g.machineName}</Link></>}
            </span>
          </div>
          <div className="space-y-3">
            {g.items.map((p) => <ProposalCard key={p.id} proposal={p} onChange={onChange} plantId={plantId} />)}
          </div>
        </section>
      ))}
    </div>
  );
}
