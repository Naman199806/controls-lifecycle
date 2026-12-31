"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Answer, Details } from "@/components/ui/page-parts";
import { Explain } from "@/components/ui/explain";
import { whatToDo } from "@/lib/glossary";
import { Badge, Card, CardHeader, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import { WhatIfLink } from "@/features/line-sim/what-if-link";
import { TrustBadge, TrustNote } from "@/features/data-quality/trust-badge";
import type { DataQuality } from "@/features/data-quality/types";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { OeeTrendChart, ParetoChart } from "./charts";
import { MetricCard } from "@/components/metric/metric-card";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio, minutesText, ratioText } from "@/features/metric-source/format";
import { GapNotice } from "./gap-notice";
import { trustWithGaps } from "./gaps";
import { changeText, emptyKpiText, formatCount, windowText } from "./logic";
import type { KpiLoss, KpiOee, LineKpis } from "./types";
import { cellText, withNotRead } from "@/features/parts-read/logic";
import { usePartsReadT } from "@/lib/i18n/partsread";
import { NotReadCell, PartsNotReadNote } from "@/features/parts-read/note";

const SourceNote = dynamic(() => import("@/features/data-source/source-note"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

/** Brief 143 order: the answer (the biggest loss in this period), three key numbers (OEE, availability,
 *  performance), the main list (top losses and downtime by reason), then under "Show details" OEE per day, downtime
 *  by machine, per shift and per machine tables, reliability and the formulas with this period's inputs (quality is
 *  there too). Every number is a rule-based calculation. */
export function LineKpiView({ data, trust, lineId }: { data: LineKpis; trust?: DataQuality | null; lineId?: string }) {
  const c = data.current;
  const empty = data.data.runs === 0 && data.data.events === 0;
  const gaps = data.gaps ?? [];
  if (empty) {
    return <div className="space-y-4"><GapNotice gaps={gaps} machines={data.gap_machines} /><EmptyState {...emptyKpiText(data.window)} /></div>;
  }
  const i = c.inputs;
  const owner = { id: data.line.id, name: data.line.name };
  const period = windowText(data.window);
  const read = (k: "oee" | "availability" | "performance") => ({
    kpi: k, value: fromRatio(c[k]), previous: fromRatio(data.previous[k]), owner, period, size: "M" as const,
  });
  const top = data.top_losses[0] ?? null;
  const oeeAction = whatToDo("oee", c.oee, data.previous.oee, top ? `${top.reason_text ?? top.label}${top.machine_name ? ` on ${top.machine_name}` : ""}` : null);
  return (
    <div className="space-y-4">
      <Answer tone={top ? "bad" : "good"} source={`${windowText(data.window)} · from the line's records, read-only.`}>
        {top ? <>Most time is lost to {top.reason_text ?? top.label}{top.machine_name ? <> on {top.machine_name}</> : null}: {minutesText(top.minutes)} in {top.events} stop{top.events === 1 ? "" : "s"}.</>
          : "No unplanned stops in this period."}
      </Answer>
      <DowntimeSource down={data.downtime} lineId={lineId} sourceLine={null} />
      {lineId && top?.machine_id && <div><WhatIfLink lineId={lineId} machineId={top.machine_id} reason={top.reason_code ?? top.reason_text} /></div>}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <MetricCard {...read("oee")} previous={null} change={{ text: changeText(data.change), tone: data.change.direction === "down" ? "danger" : "neutral" }}
          tone={data.change.direction === "down" ? "danger" : undefined} context={Boolean(lineId)}
          label={<><Explain term="oee" /> · {period} <TrustBadge trust={trustWithGaps(trust?.kpis.oee, gaps)} kpi="OEE" /></>}>
          {oeeAction && <span data-what-to-do className="block text-ink">What to do: {oeeAction}</span>}
        </MetricCard>
        <MetricCard {...read("availability")} label={<><Explain term="availability" /> · {period} <TrustBadge trust={trustWithGaps(trust?.kpis.availability, gaps)} kpi="Availability" /></>}>
          <MetricValue kpi="downtime_minutes" value={i.unplanned_downtime_minutes} owner={owner} period={period} /> unplanned down of {minutesText(i.planned_production_minutes)}
        </MetricCard>
        <MetricCard {...read("performance")} label={<><Explain term="performance" /> · {period} <TrustBadge trust={trustWithGaps(trust?.kpis.performance, gaps)} kpi="Performance" /></>}>
          {minutesText(i.ideal_output_minutes)} ideal output in {minutesText(i.run_minutes)} run
        </MetricCard>
      </div>
      {lineId && trust && (["oee", "availability", "performance", "quality"] as const).some((k) => trust.kpis[k].status === "check") && (
        <div className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card" data-trust-warning>
          <p className="mb-1 text-sm font-medium text-ink">Check the data behind these numbers</p>
          <TrustNote trust={trust.kpis.oee.status === "check" ? trust.kpis.oee : (["availability", "performance", "quality"] as const).map((k) => trust.kpis[k]).find((x) => x.status === "check")} lineId={lineId} kpi="OEE" />
        </div>
      )}
      <GapNotice gaps={gaps} machines={data.gap_machines} />
      <PartsNotReadNote value={c.parts_not_read} counted={i.good_count} rejects={i.scrap_count} />
      {c.warnings.length > 0 && (
        <ul className="rounded-lg border border-line bg-accent-soft px-4 py-2 text-sm text-ink">
          {c.warnings.map((w, n) => <li key={w}>{n === 0 && <><Explain term="coverage_warning" />: </>}{w}</li>)}
        </ul>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <TopLosses losses={data.top_losses} />
        <Card>
          <CardHeader title="Downtime by reason" subtitle={<>Unplanned only · {minutesText(data.planned_downtime_minutes)} <Explain term="planned_stop" /> time excluded</>} />
          <div className="px-4 py-3">
            {data.pareto_reason.length ? <ParetoChart losses={data.pareto_reason} /> : <p className="text-sm text-ink-muted">No unplanned stops in this period.</p>}
          </div>
        </Card>
      </div>

      <Details hint="OEE per day, downtime by machine, by shift, reliability, how it is computed">
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card>
          <CardHeader title="OEE per day" subtitle={`${windowText(data.window)} · previous period ${ratioText(data.previous.oee)}`} />
          <div className="px-2 py-3 sm:px-4">
            {data.trend.length ? <OeeTrendChart days={data.trend} gaps={gaps} lineId={lineId} /> : <p className="text-sm text-ink-muted">No production counts in this period.</p>}
          </div>
        </Card>
        <Card>
          <CardHeader title="Downtime by machine" subtitle="Unplanned stop minutes per machine" />
          <div className="px-4 py-3">
            {data.pareto_machine.length ? <ParetoChart losses={data.pareto_machine} linkMachines /> : <p className="text-sm text-ink-muted">No unplanned stops in this period.</p>}
          </div>
        </Card>
      </div>
      {data.by_shift.length > 0 && <OeeTable title="By shift" rows={data.by_shift} />}
      {data.by_machine.length > 0 && <OeeTable title="By machine" rows={data.by_machine} />}

      {data.reliability.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">Machine reliability</h2>
          <MobileCards rows={data.reliability.map((r) => ({
            key: r.machine_id, title: r.machine_name ?? r.machine_id, href: `/machines/${encodeURIComponent(r.machine_id)}`,
            cells: [["Failures", String(r.failures)], ["Unplanned down", minutesText(r.downtime_minutes)],
              ["MTBF", r.mtbf_minutes == null ? "No failures" : minutesText(r.mtbf_minutes)], ["MTTR", minutesText(r.mttr_minutes)]],
          }))} />
          <div className="hidden md:block"><Table>
            <thead><tr><Th>Machine</Th><Th className="text-right">Failures</Th><Th className="text-right">Unplanned down</Th><Th className="text-right"><Explain term="mtbf" /></Th><Th className="text-right"><Explain term="mttr" /></Th></tr></thead>
            <tbody>
              {data.reliability.map((r) => (
                <tr key={r.machine_id}>
                  <Td><Link href={`/machines/${encodeURIComponent(r.machine_id)}`} className="hover:underline">{r.machine_name ?? r.machine_id}</Link></Td>
                  <Td className="text-right tabular-nums">{r.failures}</Td>
                  <Td className="text-right tabular-nums">{minutesText(r.downtime_minutes)}</Td>
                  <Td className="text-right tabular-nums" title={r.formula.mtbf}>{r.mtbf_minutes == null ? "No failures" : minutesText(r.mtbf_minutes)}</Td>
                  <Td className="text-right tabular-nums" title={r.formula.mttr}>{minutesText(r.mttr_minutes)}</Td>
                </tr>
              ))}
            </tbody>
          </Table></div>
        </section>
      )}

      <p className="text-sm text-ink-muted"><Explain term="quality" /> <MetricValue kpi="quality" value={fromRatio(c.quality)} owner={owner} period={period} />: {formatCount(withNotRead(i.good_count, c.parts_not_read))} good · {formatCount(i.scrap_count + (c.parts_not_read?.reject ?? 0))} scrap.</p>
      <HowComputed oee={c} />
      </Details>
      {/* brief 373: last, because it arrives after the numbers and must not push them down */}
      {lineId && <SourceNote lineId={lineId} from={data.window.start} to={data.window.end} />}
    </div>
  );
}

function TopLosses({ losses }: { losses: KpiLoss[] }) {
  return (
    <Card>
      <CardHeader title="Top losses" subtitle="Machine and reason, most unplanned minutes first. Each links to the machine's lifecycle and spares risk." />
      {losses.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No unplanned stops in this period.</p> : (
        <ol className="divide-y divide-line">
          {losses.map((l, n) => (
            <li key={l.key} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
              <span aria-hidden className="w-4 shrink-0 text-xs font-medium text-ink-faint tabular-nums">{n + 1}</span>
              <div className="min-w-0 flex-1 basis-48">
                <div className="truncate font-medium text-ink">
                  {l.machine_href ? <Link href={l.machine_href} className="hover:underline">{l.machine_name ?? "Machine"}</Link> : "Line (no machine matched)"}
                </div>
                <div className="truncate text-xs text-ink-muted">{[l.reason_code, l.reason_text].filter(Boolean).join(" · ") || "No reason given"}</div>
              </div>
              <span className="text-sm tabular-nums text-ink">{minutesText(l.minutes)}</span>
              <span className="w-16 text-xs tabular-nums text-ink-muted">{l.events} stop{l.events === 1 ? "" : "s"}</span>
              {l.machine_href && (
                <Link href={`${l.machine_href}#risk`} className="flex min-h-10 items-center text-xs text-ink-muted hover:text-ink hover:underline">
                  {l.risk_score != null ? <Badge tone={l.risk_score >= 70 ? "danger" : l.risk_score >= 40 ? "accent" : "neutral"}>Risk {l.risk_score}</Badge> : "Lifecycle and spares risk"}
                </Link>
              )}
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function OeeTable({ title, rows }: { title: string; rows: KpiOee[] }) {
  const { t: pt } = usePartsReadT();
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <MobileCards rows={rows.map((r) => ({
        key: r.key, title: r.label,
        cells: [["OEE", ratioText(r.oee)], ["Availability", ratioText(r.availability)], ["Performance", ratioText(r.performance)],
          ["Quality", ratioText(r.quality)], ["Good / scrap", `${formatCount(withNotRead(r.inputs.good_count, r.parts_not_read))} / ${formatCount(r.inputs.scrap_count + (r.parts_not_read?.reject ?? 0))}${cellText(r.parts_not_read, pt) && ` (${cellText(r.parts_not_read, pt)})`}`],
          ["Unplanned down", minutesText(r.inputs.unplanned_downtime_minutes)]],
      }))} />
      <div className="hidden md:block"><Table>
        <thead>
          <tr><Th>{title === "By shift" ? "Shift" : "Machine"}</Th><Th className="text-right"><Explain term="oee" /></Th><Th className="text-right"><Explain term="availability" /></Th><Th className="text-right"><Explain term="performance" /></Th><Th className="text-right"><Explain term="quality" /></Th><Th className="text-right">Good</Th><Th className="text-right">Scrap</Th><Th className="text-right">Unplanned down</Th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <Td className="font-medium">{r.label}</Td>
              <Td className="text-right font-semibold tabular-nums" title={r.formula.oee}>{ratioText(r.oee)}</Td>
              <Td className="text-right tabular-nums" title={r.formula.availability}>{ratioText(r.availability)}</Td>
              <Td className="text-right tabular-nums" title={r.formula.performance}>{ratioText(r.performance)}</Td>
              <Td className="text-right tabular-nums" title={r.formula.quality}>{ratioText(r.quality)}</Td>
              <Td className="text-right tabular-nums">{formatCount(withNotRead(r.inputs.good_count, r.parts_not_read))}<NotReadCell value={r.parts_not_read} /></Td>
              <Td className="text-right tabular-nums">{formatCount(r.inputs.scrap_count + (r.parts_not_read?.reject ?? 0))}</Td>
              <Td className="text-right tabular-nums">{minutesText(r.inputs.unplanned_downtime_minutes)}</Td>
            </tr>
          ))}
        </tbody>
      </Table></div>
    </section>
  );
}

/** Below md, a table becomes stacked cards (design system rule). */
function MobileCards({ rows }: { rows: { key: string; title: string; href?: string; cells: [string, string][] }[] }) {
  return (
    <ul className="space-y-2 md:hidden">
      {rows.map((r) => (
        <li key={r.key} className="rounded-lg border border-line bg-surface px-4 py-3">
          <div className="font-medium text-ink">{r.href ? <Link href={r.href} className="hover:underline">{r.title}</Link> : r.title}</div>
          <dl className="mt-1 grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
            {r.cells.map(([k, val]) => (
              <div key={k} className="flex justify-between gap-2"><dt className="text-ink-muted">{k}</dt><dd className="tabular-nums text-ink">{val}</dd></div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
}

function HowComputed({ oee }: { oee: KpiOee }) {
  const order = ["planned_production_time", "availability", "performance", "quality", "oee"];
  return (
    <Card>
      <details>
        <summary className="flex min-h-10 cursor-pointer items-center gap-2 px-4 py-3 text-sm font-semibold text-ink">
          How these numbers are computed <Badge tone="info">Rule-based calculation</Badge>
        </summary>
        <div className="space-y-2 border-t border-line px-4 py-3 text-sm">
          <ul className="space-y-1 font-mono text-xs text-ink">
            {order.filter((k) => oee.formula[k]).map((k) => <li key={k}>{oee.formula[k]}</li>)}
          </ul>
          <p className="text-xs text-ink-muted">
            Planned downtime (changeover, cleaning, breaks, planned maintenance) is excluded from availability: it shortens the
            time the line was meant to run and is not counted as a loss. Overlapping stops on one line count once.
            Groups are computed from summed inputs, never by averaging ratios.
          </p>
          <p className="text-xs text-ink-faint">Source: {oee.source}</p>
        </div>
      </details>
    </Card>
  );
}
