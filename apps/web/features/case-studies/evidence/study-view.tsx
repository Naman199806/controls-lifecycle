"use client";
/** The exact study as the plant approves it and as it is exported: shared by the builder, the approval page and the
 *  export page, so what is approved is what is shown. */
import { Badge } from "@/components/ui/primitives";
import { TRUST_LABEL, TRUST_TONE } from "@/features/data-quality/logic";
import { coverageTone, pctLabel } from "@/features/stop-reasons/logic";
import { dateLabel } from "../logic";
import { MetricList } from "../case-studies-view";
import { logoShown, shownName } from "./logic";
import type { EvidenceStudy, WindowStats } from "./types";

const TONE = { good: "success", warn: "accent", bad: "neutral", none: "neutral" } as const;

function WindowRow({ label, w }: { label: string; w: WindowStats & { start: string; end: string } }) {
  return (
    <tr className="border-t border-line">
      <th scope="row" className="py-1.5 pr-3 text-left font-medium text-ink">{label}</th>
      <td className="py-1.5 pr-3 text-ink">{dateLabel(w.start)} to {dateLabel(w.end)}</td>
      <td className="py-1.5 pr-3 tabular-nums text-ink">{w.shifts} shifts</td>
      <td className="py-1.5 pr-3"><Badge tone={TRUST_TONE.trusted}>{TRUST_LABEL.trusted}</Badge></td>
      <td className="py-1.5"><Badge tone={TONE[coverageTone(w.coverage)]}>{pctLabel(w.coverage)} of downtime has a reason</Badge></td>
    </tr>
  );
}

export function StudyView({ study, approvedLine }: { study: EvidenceStudy; approvedLine?: string }) {
  const r = study.result;
  const logo = logoShown(study);
  return (
    <article className="space-y-3" aria-label="Case study">
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">{shownName(study)}</p>
          <h3 className="mt-0.5 text-lg font-semibold text-ink">{study.title}</h3>
        </div>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {logo && <img src={logo.data_url} alt={`${shownName(study)} logo`} className="max-h-12 max-w-32 object-contain" />}
      </header>
      <p className="text-sm text-ink">{study.summary}</p>
      <MetricList metrics={r.metrics} showSource={false} />
      <div className="overflow-x-auto">
        <table className="w-full text-sm" aria-label="Comparison windows">
          <thead className="sr-only"><tr><th>Window</th><th>Dates</th><th>Shifts</th><th>Data trust</th><th>Reason coverage</th></tr></thead>
          <tbody><WindowRow label="Before" w={r.before} /><WindowRow label="After" w={r.after} /></tbody>
        </table>
      </div>
      <p className="text-xs text-ink-muted">
        Same shift pattern{r.product ? `, same product (${r.product})` : r.product_matched ? "" : ", all products (not enough of one product on both sides)"}.
        {" "}Only shifts with trusted data are compared, the same number on each side, nearest to the fix.
        {study.tickets + study.line_book_changes > 0 ? ` Involved: ${study.tickets} ${study.tickets === 1 ? "ticket" : "tickets"}, ${study.line_book_changes} line book ${study.line_book_changes === 1 ? "change" : "changes"}.` : ""}
      </p>
      {approvedLine && <p className="border-t border-line pt-2 text-sm font-medium text-ink">{approvedLine}</p>}
    </article>
  );
}
