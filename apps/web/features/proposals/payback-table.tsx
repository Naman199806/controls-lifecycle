"use client";
import { useState } from "react";
import { Badge, Button } from "@/components/ui/primitives";
import { formatPercentRange, formatRange, paybackRows } from "./logic";
import type { PaybackResult } from "./types";

/** The calculator's answer: every row computed by rules.payback, with its formula on request. */
export function PaybackTable({ payback }: { payback: PaybackResult }) {
  const [showFormulas, setShowFormulas] = useState(false);
  const rows = paybackRows(payback);
  const i = payback.inputs;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Payback</span>
        <Badge tone={payback.is_estimate ? "accent" : "neutral"}>{payback.is_estimate ? "Estimated range" : "Estimated"}</Badge>
        <span className="text-xs text-ink-faint">Calculator {payback.calculator_version} · no guarantees</span>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setShowFormulas((v) => !v)} aria-expanded={showFormulas}>
          {showFormulas ? "Hide formulas" : "Show formulas"}
        </Button>
      </div>
      <dl className="divide-y divide-line rounded-md border border-line">
        {rows.map((r) => (
          <div key={r.label} className="px-3 py-2">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-sm text-ink-muted">{r.label}</dt>
              <dd className="text-right text-sm font-medium tabular-nums text-ink">{r.value}</dd>
            </div>
            {showFormulas && r.formula && <p className="mt-1 font-mono text-[12px] leading-snug text-ink-faint">{r.formula}</p>}
          </div>
        ))}
      </dl>
      <p className="text-xs text-ink-faint">
        Inputs: loss {formatRange({ low: i.loss_minutes_per_week, high: i.loss_minutes_per_week }, 1, "min/week")} from the MES data ·
        expected reduction {formatPercentRange(i.expected_reduction)} · {i.weeks_per_year ?? 50} weeks a year.
        Money is in your plant&apos;s currency, as entered.
      </p>
      {payback.warnings.length > 0 && (
        <ul className="rounded-md bg-accent-soft px-3 py-2 text-sm text-ink">
          {payback.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      {showFormulas && <p className="text-xs text-ink-faint">{payback.source}</p>}
    </div>
  );
}
