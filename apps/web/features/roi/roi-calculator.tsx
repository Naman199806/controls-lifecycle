"use client";
/** Downtime cost and ROI calculator in the app (brief 134). Prefilled from the line's own downtime (last 28 days) and
 *  its cost per hour setting; every number stays editable. The Racklore effects are labelled assumptions. Numbers come
 *  from rules.roi (POST /public/roi), or its tested mirror offline. Read-only: nothing here writes anywhere. */
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Skeleton, Stat, cx } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { useLoad } from "@/features/plants/use-load";
import dynamic from "next/dynamic";
import { downloadRoiPdf, estimateRoi, loadBaseline, BASELINE_DAYS } from "./api";
import { ASSUMPTION_LABEL, DEFAULT_INPUTS, INDUSTRIES, inputsFromBaseline, money, parseNumber } from "./logic";
import type { RoiBaseline, RoiIndustry, RoiInputs, RoiResult } from "./types";

const RecentSource = dynamic(() => import("@/features/data-source/recent-source"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

type Form = Record<Exclude<keyof RoiInputs, "industry">, string> & { industry: RoiIndustry };

const toForm = (i: RoiInputs): Form => ({
  industry: i.industry, cost_per_hour: i.cost_per_hour == null ? "" : String(i.cost_per_hour),
  stops_per_month: String(i.stops_per_month), minutes_to_fix: String(i.minutes_to_fix),
  repeat_share_pct: String(i.repeat_share_pct), lines: String(i.lines),
  fix_time_reduction_pct: String(i.fix_time_reduction_pct), repeat_reduction_pct: String(i.repeat_reduction_pct),
});

const fromForm = (f: Form): RoiInputs => ({
  industry: f.industry, cost_per_hour: parseNumber(f.cost_per_hour),
  stops_per_month: parseNumber(f.stops_per_month) ?? Number.NaN, minutes_to_fix: parseNumber(f.minutes_to_fix) ?? Number.NaN,
  repeat_share_pct: parseNumber(f.repeat_share_pct) ?? Number.NaN, lines: parseNumber(f.lines) ?? Number.NaN,
  fix_time_reduction_pct: parseNumber(f.fix_time_reduction_pct) ?? Number.NaN,
  repeat_reduction_pct: parseNumber(f.repeat_reduction_pct) ?? Number.NaN,
});

export function RoiCalculator({ lineId }: { lineId: string | null }) {
  const base = useLoad<RoiBaseline | null>(() => (lineId ? loadBaseline(lineId) : Promise.resolve(null)), [lineId]);
  const loading = !!lineId && base.data === null && base.error === null;
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        eyebrow="Downtime cost and ROI"
        title="What unplanned downtime costs this line"
        description="The cost a year today, what Racklore could save on assumptions you can change, the price and the payback. An estimate for planning, not a guarantee."
      />
      {base.error ? <ErrorNotice error={base.error} className="mb-4" /> : null}
      {loading ? <LoadingState /> : <Calculator key={lineId ?? "none"} lineId={lineId} baseline={base.data} />}
    </div>
  );
}

function LoadingState() {
  return (
    <div className="grid gap-4 lg:grid-cols-[5fr_6fr]" aria-busy="true" aria-label="Loading the line's downtime">
      <Card className="space-y-3 px-4 py-3">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</Card>
      <div className="grid grid-cols-2 gap-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24 w-full" />)}</div>
    </div>
  );
}

function Calculator({ lineId, baseline }: { lineId: string | null; baseline: RoiBaseline | null }) {
  const [form, setForm] = useState<Form>(() => toForm(inputsFromBaseline(baseline)));
  const [result, setResult] = useState<RoiResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [pdfError, setPdfError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const inputs = useMemo(() => fromForm(form), [form]);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      estimateRoi(inputs).then((r) => { if (live) { setResult(r); setError(null); } }, (e) => { if (live) setError(e); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [inputs]);

  const set = (k: keyof Form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const industry = INDUSTRIES.find((i) => i.key === form.industry);
  const fromLine = baseline != null;

  async function pdf() {
    setBusy(true);
    setPdfError(null);
    try { await downloadRoiPdf(inputs); } catch (e) { setPdfError(e); } finally { setBusy(false); }
  }

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[5fr_6fr]">
      <Card className="print:shadow-none">
        <CardHeader title="Your line" subtitle={fromLine ? "Prefilled from this line's own data. Change any number." : "Example figures. Replace them with your own."} />
        <div className="space-y-3 px-4 py-3">
          {fromLine && lineId && <RecentSource lineId={lineId} days={BASELINE_DAYS} />}
          {fromLine ? (
            <p className="rounded-md bg-surface-sunken px-3 py-2 text-xs text-ink-muted" data-testid="roi-baseline">
              From the line: {baseline.basis} Cost per hour from line settings: {baseline.cost_per_hour == null ? "not set" : money(baseline.cost_per_hour)} ({baseline.cost_source}).
            </p>
          ) : lineId ? (
            <EmptyState title="No downtime data for this line yet"
              body={`Upload a MES downtime export (Line > KPIs & losses) to prefill the last ${BASELINE_DAYS} days. Until then, the example figures below are used.`}
              action={<Link className="text-sm font-medium text-accent-strong underline" href={`/lines/${encodeURIComponent(lineId)}`}>Open the line</Link>} />
          ) : null}
          <Field label="Industry" hint="Sets a cited default cost per hour, used only for its own industry.">
            <Select value={form.industry} onChange={set("industry")} aria-label="Industry">
              {INDUSTRIES.map((i) => <option key={i.key} value={i.key}>{i.label}{i.cost_per_hour ? ` (${money(i.cost_per_hour)} an hour)` : ""}</option>)}
            </Select>
          </Field>
          <Field label="Cost per downtime hour (USD)" hint={industry?.cost_per_hour ? "Leave empty to use the industry figure." : "Enter your plant's figure."}>
            <Input inputMode="decimal" value={form.cost_per_hour} onChange={set("cost_per_hour")}
              placeholder={industry?.cost_per_hour ? String(industry.cost_per_hour) : "Your figure"} aria-label="Cost per downtime hour" />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Unplanned stops per month, per line"><Input inputMode="decimal" value={form.stops_per_month} onChange={set("stops_per_month")} /></Field>
            <Field label="Average minutes to fix"><Input inputMode="decimal" value={form.minutes_to_fix} onChange={set("minutes_to_fix")} /></Field>
            <Field label="Share of stops that are repeats (%)"><Input inputMode="decimal" value={form.repeat_share_pct} onChange={set("repeat_share_pct")} /></Field>
            <Field label="Lines"><Input inputMode="numeric" value={form.lines} onChange={set("lines")} /></Field>
          </div>
          <fieldset className="rounded-md border border-dashed border-accent px-3 py-3">
            <legend className="px-1 text-sm font-semibold text-ink">Racklore effect <Badge tone="accent">{ASSUMPTION_LABEL}</Badge></legend>
            <p className="mb-2 text-xs text-ink-muted">Conservative starting points, not measured results.</p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Minutes to fix reduced by (%)"><Input inputMode="decimal" value={form.fix_time_reduction_pct} onChange={set("fix_time_reduction_pct")} /></Field>
              <Field label="Repeat stops reduced by (%)"><Input inputMode="decimal" value={form.repeat_reduction_pct} onChange={set("repeat_reduction_pct")} /></Field>
            </div>
            <Button size="sm" variant="ghost" className="mt-2 print:hidden" onClick={() => setForm((f) => ({
              ...f, fix_time_reduction_pct: String(DEFAULT_INPUTS.fix_time_reduction_pct),
              repeat_reduction_pct: String(DEFAULT_INPUTS.repeat_reduction_pct) }))}>Reset assumptions</Button>
          </fieldset>
        </div>
      </Card>

      <section aria-live="polite" aria-label="The estimate" className="space-y-4">
        {error ? <ErrorNotice error={error} /> : null}
        {!result && !error ? <div className="grid grid-cols-2 gap-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24 w-full" />)}</div> : null}
        {result ? <Results result={result} stale={!!error} /> : null}
        <div className="flex flex-wrap gap-2 print:hidden">
          <Button variant="primary" onClick={pdf} disabled={busy || !result || !!error}>{busy ? "Preparing PDF" : "Download as PDF"}</Button>
        </div>
        {pdfError ? <ErrorNotice error={pdfError} /> : null}
      </section>
    </div>
  );
}

function Results({ result: r, stale }: { result: RoiResult; stale: boolean }) {
  const lines = `${r.lines} line${r.lines === 1 ? "" : "s"}`;
  return (
    <div className={cx("space-y-4", stale && "opacity-50")}>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Stat label="Downtime cost a year today" value={money(r.downtime_cost_today)} hint={`${r.downtime_hours_today} hours of unplanned downtime`} tone="danger" />
        <Stat label="Estimated saving a year" value={money(r.saving_per_year)} hint={`${r.hours_saved} hours, on the assumptions`} tone="accent" />
        <Stat label="Racklore price a year" value={money(r.price_per_year)} hint={`${lines}, after a free 30-day pilot`} />
        <Stat label="Payback" value={r.payback_weeks == null ? "No payback" : `${r.payback_weeks} ${r.payback_weeks === 1 ? "week" : "weeks"}`} hint="price a year / weekly saving" />
      </div>
      <Card className="px-4 py-3">
        <p className="border-l-2 border-accent pl-3 text-sm text-ink" data-testid="roi-sensitivity">{r.sensitivity.text}</p>
        <p className="mt-3 text-xs text-ink-muted">
          Cost per hour {money(r.cost_per_hour)}: {r.cost_source.citation}{" "}
          {r.cost_source.url ? <a className="text-accent-strong underline" href={r.cost_source.url} target="_blank" rel="noreferrer">Source</a> : null}
        </p>
      </Card>
      <Card>
        <CardHeader title="How it is worked out" subtitle={`Calculator ${r.calculator_version}`} />
        <ol className="space-y-2 px-4 py-3">
          {r.formulas.map((f) => (
            <li key={f.key} className="text-sm">
              <span className="font-medium text-ink">{f.label}</span>
              <span className="block break-words font-mono text-xs text-ink-muted">{f.filled}</span>
            </li>
          ))}
        </ol>
        <ul className="space-y-1 border-t border-line px-4 py-3 text-xs text-ink-muted">
          <li>{r.price_note}</li>
          {r.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      </Card>
    </div>
  );
}
