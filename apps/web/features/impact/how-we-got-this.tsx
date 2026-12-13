"use client";
/** "How we got this number" (brief 140): any page that shows the impact number can open this. It lists the two
 *  windows, the records used, every figure with its arithmetic, each comparability check (passed or not, never
 *  hidden), the cost per hour and where it comes from, and the method version. Display only: every value comes from
 *  `rules.impact` through the API (or its tested mirror in the offline demo). Nothing here writes anywhere. */
import { useId, useState } from "react";
import { Explain } from "@/components/ui/explain";
import { Badge, Button, Card, CardHeader, Stat, cx } from "@/components/ui/primitives";
import { CHECK_LABEL, dollarsText, minutesText } from "./logic";
import type { ImpactResult } from "./types";

const SOURCE_LABEL: Record<ImpactResult["source"], string> = {
  stops: "Stops from the line's stop log (MES / PLC)",
  work_orders: "Failure work orders from the CMMS (no stop log for these windows)",
  none: "No stops or failure work orders in either window",
};

/** The button plus the panel it opens, under any number. `defaultOpen` for screenshots and print. */
export function HowWeGotThis({ impact, defaultOpen = false, label = "How we got this number" }:
  { impact: ImpactResult; defaultOpen?: boolean; label?: string }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div>
      <Button variant="ghost" size="sm" className="min-h-11 md:min-h-0" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
        {open ? "Hide how we got this number" : label}
      </Button>
      {open && <div id={id} className="mt-2"><ImpactMethod impact={impact} /></div>}
    </div>
  );
}

/** The panel itself: windows, records, figures with formulas, checks, cost, method. */
export function ImpactMethod({ impact: r }: { impact: ImpactResult }) {
  const flagged = r.checks.filter((c) => !c.ok).length;
  return (
    <Card>
      <CardHeader
        title="How we got this number"
        subtitle={`Rule ${r.method_version}, the same everywhere Racklore shows MTTR, repeat stops or recovered minutes.`}
        actions={<Badge tone={flagged ? "danger" : "success"}>{flagged ? `${flagged} check${flagged === 1 ? "" : "s"} to read` : "All checks passed"}</Badge>}
      />
      <div className="space-y-4 px-4 py-3 text-sm">
        <dl className="grid gap-3 sm:grid-cols-2">
          {[r.baseline, r.pilot].map((s) => (
            <div key={s.label} className="rounded-md bg-surface-sunken px-3 py-2">
              <dt className="text-xs uppercase tracking-wide text-ink-muted">{s.label.toLowerCase().startsWith("base") ? <Explain term="baseline" /> : <Explain term="pilot_window" />} window</dt>
              <dd className="mt-1 tabular-nums text-ink">
                {s.start} to {s.end} <span className="text-ink-muted">({s.days} days)</span>
              </dd>
              <dd className="mt-0.5 text-xs text-ink-muted tabular-nums">
                {s.records_in} records in · {s.excluded_missing_end} left out (no end time) · {s.stops} counted
              </dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-ink-muted">Records used: {SOURCE_LABEL[r.source]}.</p>

        <section aria-label="Figures">
          <h3 className="text-xs uppercase tracking-wide text-ink-muted">Each number and its arithmetic</h3>
          <ul className="mt-2 divide-y divide-line">
            {r.figures.map((f) => (
              <li key={f.key} className="py-2">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium text-ink">{f.label}</span>
                  <span className="tabular-nums text-ink">
                    {f.unit === "usd/month" ? `${dollarsText(f.value)} a month` : f.unit === "stops" ? `${f.value ?? "n/a"} stops`
                      : `${minutesText(f.value)} ${f.unit === "minutes" ? "min" : "min a month"}`}
                  </span>
                </div>
                <p className="mt-0.5 break-words font-mono text-[12px] text-ink-muted">{f.formula}</p>
              </li>
            ))}
          </ul>
        </section>

        <section aria-label="Checks">
          <h3 className="text-xs uppercase tracking-wide text-ink-muted">Checks, shown whether they pass or not</h3>
          <ul className="mt-2 space-y-2">
            {r.checks.map((c) => (
              <li key={c.key} className="flex items-start gap-2">
                <Badge tone={c.ok ? "success" : c.blocking ? "danger" : "info"}>{c.ok ? "Passed" : c.blocking ? "No comparison" : "Flagged"}</Badge>
                <div>
                  <div className="font-medium text-ink">{CHECK_LABEL[c.key] ?? c.key}</div>
                  <p className="text-ink-muted">{c.message}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section aria-label="Cost per hour" className="rounded-md bg-surface-sunken px-3 py-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-ink">Cost of downtime: {dollarsText(r.cost.cost_per_hour)} an hour</span>
            <Badge tone={r.cost.basis === "plant" ? "neutral" : "accent"}>{r.cost.basis === "plant" ? "Plant's own figure" : "Public benchmark"}</Badge>
          </div>
          <p className="mt-1 text-xs text-ink-muted">
            {r.cost.citation}
            {r.cost.url && <> <a className="text-accent-strong underline" href={r.cost.url} target="_blank" rel="noreferrer">Source</a></>}
          </p>
        </section>

        <p className="text-xs text-ink-faint">
          {r.method_source} The full method with a worked example is in <span className="font-mono">{r.method_doc}</span>.
          Measured from the plant&apos;s own records, read-only.
        </p>
      </div>
    </Card>
  );
}

/** The headline tiles a page shows above the explainer. Too few stops: says so instead of a number. */
export function ImpactTiles({ impact: r, className }: { impact: ImpactResult; className?: string }) {
  const ok = r.status === "ok";
  return (
    <div className={cx("grid grid-cols-2 gap-4 lg:grid-cols-4", className)}>
      <Stat label={<><Explain term="recovered" /> a month</>} tone={ok ? "accent" : undefined}
        value={ok ? minutesText(r.recovered_minutes_per_month) : "Too few stops"}
        hint={ok ? `${minutesText(r.recovered_from_faster_fixes)} from faster fixes, ${minutesText(r.recovered_from_fewer_stops)} from fewer stops` : r.message} />
      <Stat label={<><Explain term="mttr" />, minutes</>} value={`${minutesText(r.mttr_before_minutes)} → ${minutesText(r.mttr_after_minutes)}`} hint="Baseline → pilot, mean minutes to running again" />
      <Stat label={<Explain term="repeat_stop" />} value={`${r.repeat_stops_before} → ${r.repeat_stops_after}`} hint="Same fault, same machine, within 14 days" />
      <Stat label={r.cost.basis === "plant" ? "Value a month" : "Value a month (benchmark)"}
        value={r.dollars_per_month == null ? "—" : dollarsText(r.dollars_per_month)}
        hint={r.cost.basis === "plant" ? "At the plant's own cost per hour" : "At a public benchmark, not this plant's figure"} />
    </div>
  );
}
