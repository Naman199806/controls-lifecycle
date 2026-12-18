"use client";
/** A report pack as the recipient gets it: sections of figures and rows, written with the same components and formatter as the
 *  pages (brief 236), so a number here reads exactly as it does on the page. Read-only. */
import Link from "next/link";
import { MetricValue } from "@/components/metric/metric-value";
import { Badge } from "@/components/ui/primitives";
import { formatMetric } from "../metric-source/format";
import type { PackCell, PackDoc, PackRow } from "./types";

function Figure({ c }: { c: PackCell }) {
  const value = c.kpi
    ? <MetricValue kpi={c.kpi} value={c.value} unit={c.unit} status={c.status} period={undefined} className="font-semibold tabular-nums text-ink" />
    : <span className="font-semibold tabular-nums text-ink" data-status={c.status}>{formatMetric(c.value, c.unit)}</span>;
  return (
    <div className="min-w-0" data-testid="pack-cell">
      <div className="text-xs font-medium text-ink-muted">{c.label}</div>
      <div className="text-lg">{value}</div>
      {c.goal_display && <div className="text-xs text-ink-muted">Goal {c.goal_display}</div>}
      {c.normal_display && <div className="text-xs text-ink-muted">Normal {c.normal_display}</div>}
      {c.status === "partial" && <Badge tone="accent">Partial data</Badge>}
      {c.note && <div className="text-xs text-ink-faint">{c.note}</div>}
    </div>
  );
}

function Row({ r }: { r: PackRow }) {
  const label = r.href ? <Link href={r.href} className="font-medium text-ink hover:underline">{r.label}</Link> : <span className="font-medium text-ink">{r.label}</span>;
  return (
    <li className="flex flex-wrap items-start gap-x-6 gap-y-1 px-4 py-2" data-testid="pack-row" data-line={r.line_id}>
      <div className="min-w-40 flex-1 text-sm">{label}{r.detail && <div className="text-xs text-ink-muted">{r.detail}</div>}</div>
      {r.cells.length > 0 && <div className="flex flex-wrap gap-x-6 gap-y-1">{r.cells.map((c, i) => <Figure key={i} c={c} />)}</div>}
    </li>
  );
}

export function PackView({ pack }: { pack: PackDoc }) {
  return (
    <article className="space-y-4" data-testid="pack" data-pack={pack.key} aria-label={`${pack.title}, ${pack.period.label}`}>
      <header>
        <h3 className="text-base font-semibold text-ink">{pack.title} · {pack.period.label}</h3>
        <p className="text-xs text-ink-muted">For {pack.recipient.name || "you"}{pack.recipient.department ? `, ${pack.recipient.department}` : ""}. Only what you can open.</p>
      </header>
      {pack.sections.map((s) => (
        <section key={s.key} className="rounded-lg border border-line bg-surface shadow-card" data-testid="pack-section" data-section={s.key}>
          <h4 className="border-b border-line px-4 py-2 text-sm font-semibold text-ink">{s.title}</h4>
          {s.note && <p className="px-4 pt-2 text-xs text-ink-muted">{s.note}</p>}
          {s.cells.length > 0 && <div className="flex flex-wrap gap-x-8 gap-y-2 px-4 py-3">{s.cells.map((c, i) => <Figure key={i} c={c} />)}</div>}
          {s.rows.length > 0 && <ul className="divide-y divide-line">{s.rows.map((r, i) => <Row key={i} r={r} />)}</ul>}
          {s.more > 0 && <p className="px-4 pb-2 text-xs text-ink-muted">and {s.more} more on the page</p>}
          {s.cells.length === 0 && s.rows.length === 0 && <p className="px-4 py-3 text-sm text-ink-muted">{s.empty}</p>}
        </section>
      ))}
      <p className="text-xs text-ink-faint">{pack.footer}</p>
    </article>
  );
}
