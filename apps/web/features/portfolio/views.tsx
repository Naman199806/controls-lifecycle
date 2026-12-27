"use client";
/** Portfolio views (brief 301): plants and lines side by side, like for like. Ranking is the API's; nothing here compares people. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { MetricTrend } from "@/components/metric/metric-trend";
import { MetricValue } from "@/components/metric/metric-value";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Button, ButtonLink } from "@/components/ui/primitives";
import { fromRatio, minutesText, ratioText } from "@/features/metric-source/format";
import { exportCsv, exportPdf } from "./api";
import { FOOTER, FRESHNESS_LABEL, changeText, markText, portfolioHref, rankText } from "./logic";
import type { Filters, Mark, Portfolio, PortfolioLine, PortfolioPlant } from "./types";

type Row = { rank: number | null; marks: Mark[]; oee: number | null; trend: (number | null)[]; change_points: number | null;
  top_loss: PortfolioPlant["top_loss"]; critical_open: number; freshness: PortfolioPlant["freshness"]; last_data_at: string | null };

const percent = (r: number | null) => (r == null ? null : Math.round(r * 1000) / 10);

function sharedColumns<T extends Row>(f: Filters, who: (r: T) => { id: string; name: string }): Column<T>[] {
  return [
    { id: "rank", header: "Rank", numeric: true, phone: 2, value: (r) => r.rank, sortValue: (r) => r.rank ?? 999,
      cell: (r) => (r.rank != null ? <span data-rank={r.rank} className="font-medium tabular-nums">#{r.rank}</span> : <span className="text-ink-muted">{rankText(null)}</span>) },
    { id: "oee", header: "OEE", unit: "%", numeric: true, phone: 3, value: (r) => percent(r.oee),
      cell: (r) => <MetricValue kpi="oee" value={fromRatio(r.oee)} owner={who(r)} /> },
    { id: "trend", header: `${f.weeks}-week OEE`, sortable: false, noExport: true, value: () => "",
      cell: (r) => <MetricTrend kpi="oee" values={r.trend.map(fromRatio)} label={`OEE over the last ${f.weeks} weeks: ${r.trend.map(ratioText).join(", ")}`} /> },
    { id: "change", header: `Change over ${f.weeks} weeks`, unit: "pts", numeric: true, value: (r) => r.change_points, cell: (r) => changeText(r.change_points) },
    { id: "loss", header: "Top loss", filter: "select", value: (r) => r.top_loss?.label ?? "None recorded",
      cell: (r) => (r.top_loss ? `${r.top_loss.label} (${minutesText(r.top_loss.minutes)})` : <span className="text-ink-muted">None recorded</span>) },
    { id: "critical", header: "Open critical", numeric: true, value: (r) => r.critical_open,
      cell: (r) => (r.critical_open ? <Badge tone="danger">{r.critical_open}</Badge> : <span className="text-ink-muted">0</span>) },
    { id: "data", header: "Data", filter: "select", value: (r) => FRESHNESS_LABEL[r.freshness],
      cell: (r) => <span data-freshness={r.freshness}><Badge tone={r.freshness === "fresh" ? "success" : r.freshness === "stale" ? "danger" : "neutral"}>{FRESHNESS_LABEL[r.freshness]}</Badge></span> },
    { id: "marks", header: "Not compared because", value: (r) => markText(r.marks), phone: 4,
      cell: (r) => (r.marks.length ? <span data-marked="true" className="text-sm text-ink">{markText(r.marks)}</span> : <span className="text-ink-muted">Compared</span>) },
  ];
}

export function PlantTable({ rows, filters }: { rows: PortfolioPlant[]; filters: Filters }) {
  const columns: Column<PortfolioPlant>[] = [
    { id: "plant", header: "Plant", pinned: true, phone: 1, value: (r) => r.plant_name },
    ...sharedColumns<PortfolioPlant>(filters, (r) => ({ id: r.plant_id, name: r.plant_name })),
    { id: "ranked", header: "Lines compared", numeric: true, value: (r) => r.ranked_lines, cell: (r) => `${r.ranked_lines} of ${r.lines}` },
    { id: "map", header: "Floor plan", sortable: false, noExport: true, value: () => "",
      cell: (r) => <Link className="font-medium text-ink underline" href={`/plants/${encodeURIComponent(r.plant_id)}/map`}>Plant map</Link> },
    { id: "3d", header: "3D", sortable: false, noExport: true, value: () => "", cell: (r) => <Link className="font-medium text-ink underline" href={`/plants/${encodeURIComponent(r.plant_id)}/map?view=3d&at=plants`}>Open in 3D</Link> },
  ];
  return <DataTable tableId="portfolio-plants" label="Plants" noun={{ one: "plant", many: "plants" }} columns={columns} rows={rows}
    rowId={(r) => r.plant_id} rowHref={(r) => portfolioHref(filters, { plant: r.plant_id })} csvName="portfolio-plants" />;
}

export function LineTable({ rows, filters }: { rows: PortfolioLine[]; filters: Filters }) {
  const columns: Column<PortfolioLine>[] = [
    { id: "line", header: "Line", pinned: true, phone: 1, value: (r) => r.line_name,
      cell: (r) => <span>{r.line_name} {r.sample && <Badge tone="info">Sample data</Badge>}</span> },
    { id: "plant", header: "Plant", filter: "select", value: (r) => r.plant_name },
    ...sharedColumns<PortfolioLine>(filters, (r) => ({ id: r.line_id, name: r.line_name })),
  ];
  return <DataTable tableId="portfolio-lines" label="Lines" noun={{ one: "line", many: "lines" }} columns={columns} rows={rows}
    rowId={(r) => r.line_id} rowHref={(r) => `/lines/${encodeURIComponent(r.line_id)}`} csvName="portfolio-lines" />;
}

/** The filters live in the address, so a view can be shared and the back button works. */
export function FilterBar({ data, filters }: { data: Portfolio; filters: Filters }) {
  const router = useRouter();
  const pick = (label: string, active: boolean, href: string, id: string) => (
    <ButtonLink href={href} variant={active ? "primary" : "secondary"} size="sm" aria-current={active ? "true" : undefined} data-filter={id}>{label}</ButtonLink>
  );
  return (
    <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Portfolio filters">
      <div className="flex gap-1" role="group" aria-label="Weeks shown">
        {pick("4 weeks", filters.weeks === 4, portfolioHref(filters, { weeks: 4 }), "weeks-4")}
        {pick("13 weeks", filters.weeks === 13, portfolioHref(filters, { weeks: 13 }), "weeks-13")}
      </div>
      <div className="flex gap-1" role="group" aria-label="Which rows">
        {pick("All", filters.show === "all", portfolioHref(filters, { show: "all" }), "show-all")}
        {pick("Compared only", filters.show === "compared", portfolioHref(filters, { show: "compared" }), "show-compared")}
      </div>
      <label className="flex items-center gap-2 text-sm text-ink-muted">
        Plant
        <select className="min-h-11 rounded-md border border-line bg-surface px-2 text-sm text-ink md:min-h-0 md:py-1" value={filters.plant ?? ""}
          onChange={(e) => router.push(portfolioHref(filters, { plant: e.target.value || null }))}>
          <option value="">All plants</option>
          {data.plants.map((p) => <option key={p.plant_id} value={p.plant_id}>{p.plant_name}</option>)}
        </select>
      </label>
    </div>
  );
}

export function ExportBar({ filters }: { filters: Filters }) {
  const [note, setNote] = useState("");
  const run = async (fn: (f: Filters) => Promise<boolean>, what: string) => {
    setNote("");
    try { setNote((await fn(filters)) ? "" : `${what} needs the Racklore API: connect it to export.`); }
    catch { setNote(`The ${what} did not download. Try again.`); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="portfolio-export">
      <Button size="sm" onClick={() => run(exportCsv, "CSV")}>Export CSV</Button>
      <Button size="sm" onClick={() => run(exportPdf, "PDF")}>Export one-page PDF</Button>
      <span role="status" className="text-xs text-ink-muted">{note}</span>
    </div>
  );
}

export function Explainer({ data }: { data: Portfolio }) {
  const left = data.lines.filter((l) => !l.comparable);
  return (
    <div className="space-y-2">
      <p className="text-sm text-ink-muted" data-testid="like-for-like">
        Like for like: only lines on KPI definition <span className="font-mono text-ink">{data.definition_id}</span> with trusted, fresh data are ranked
        and counted in a plant’s figure. {FOOTER}
      </p>
      {data.sample && <p className="text-xs text-ink-muted" data-testid="sample-note">Sample data: not from a real plant.</p>}
      {left.length > 0 && (
        <div role="note" data-testid="marked-note" className="rounded-lg border border-line-strong bg-surface-sunken px-4 py-3 text-sm text-ink">
          <p className="font-semibold">{left.length} line{left.length === 1 ? " is" : "s are"} marked, not ranked</p>
          <ul className="mt-1 list-disc pl-5 text-ink-muted">
            {left.map((l) => <li key={l.line_id}><Link className="font-medium text-ink underline" href={`/lines/${encodeURIComponent(l.line_id)}`}>{l.line_name}</Link>{" "}
              ({l.plant_name}): {markText(l.marks)}</li>)}
          </ul>
        </div>
      )}
      {data.truncated && <p className="text-xs text-danger">Only the first 200 lines are shown.</p>}
    </div>
  );
}

