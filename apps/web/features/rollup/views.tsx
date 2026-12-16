"use client";
/** Plant and company roll-up views (brief 219). Totals come from the API, weighted by planned production time. */
import Link from "next/link";
import { useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Stat } from "@/components/ui/primitives";
import { Sparkline } from "@/features/home/plant-scorecard";
import { getOperations, setOperations } from "./api";
import { STATUS_LABEL, STATUS_TONE, lineList, minutesText, pctText, pctValue, signedMinutes } from "./logic";
import type { HelpRow, LineRow, Losses, OperationsPerson, PlantRow, Totals } from "./types";
import { useLoad } from "@/features/plants/use-load";

const lineHref = (id: string) => `/lines/${encodeURIComponent(id)}`;
const plantHref = (id: string) => `/plants/${encodeURIComponent(id)}/overview`;

type Numbers = Pick<Totals, "availability" | "performance" | "quality" | "oee" | "trend" | "downtime_minutes"
  | "recovered_minutes" | "coverage_pct" | "open_tickets" | "overdue_tickets" | "projects_at_risk">;

/** The number columns both tables share. */
function numberColumns<T>(of: (row: T) => Numbers): Column<T>[] {
  const pct = (id: "availability" | "performance" | "quality", header: string): Column<T> => ({
    id, header, unit: "%", numeric: true, value: (r) => pctValue(of(r)[id]), cell: (r) => pctText(of(r)[id]),
  });
  const count = (id: "downtime_minutes" | "recovered_minutes" | "open_tickets" | "overdue_tickets" | "projects_at_risk",
    header: string, unit?: string): Column<T> => ({ id, header, unit, numeric: true, value: (r) => Math.round(of(r)[id]) });
  return [
    pct("availability", "Availability"), pct("performance", "Performance"), pct("quality", "Quality"),
    count("downtime_minutes", "Downtime", "min"), count("recovered_minutes", "Recovered (verified)", "min"),
    { id: "coverage", header: "Reason coverage", unit: "%", numeric: true, value: (r) => of(r).coverage_pct,
      cell: (r) => (of(r).coverage_pct == null ? "—" : `${of(r).coverage_pct!.toFixed(1)}%`) },
    count("open_tickets", "Open tickets"), count("overdue_tickets", "Overdue"), count("projects_at_risk", "Projects at risk"),
  ];
}

function oeeColumns<T>(of: (row: T) => Numbers): Column<T>[] {
  return [
    { id: "oee", header: "OEE", unit: "%", numeric: true, phone: 2, value: (r) => pctValue(of(r).oee), cell: (r) => pctText(of(r).oee) },
    { id: "trend", header: "4-week OEE", sortable: false, noExport: true, value: () => "",
      cell: (r) => <Sparkline values={of(r).trend} label={`OEE over the last 4 weeks: ${of(r).trend.map(pctText).join(", ")}`} /> },
  ];
}

export function LineTable({ rows }: { rows: LineRow[] }) {
  const columns: Column<LineRow>[] = [
    { id: "line", header: "Line", pinned: true, phone: 1, value: (r) => r.line_name },
    ...oeeColumns<LineRow>((r) => r),
    { id: "trust", header: "Data", phone: 3, filter: "select", value: (r) => STATUS_LABEL[r.status] ?? r.status,
      cell: (r) => (
        <span data-line-status={r.status} title={r.trust_reasons.join("; ")}>
          <Badge tone={STATUS_TONE[r.status] ?? "neutral"}>{STATUS_LABEL[r.status] ?? r.status}</Badge>
          {r.sample && <> <Badge tone="info">Sample data</Badge></>}
        </span>
      ) },
    ...numberColumns<LineRow>((r) => r),
  ];
  return <DataTable tableId="plant-overview" label="Lines of this plant" noun={{ one: "line", many: "lines" }} columns={columns}
    rows={rows} rowId={(r) => r.line_id} rowHref={(r) => lineHref(r.line_id)} csvName="plant-overview" />;
}

export function PlantTable({ rows }: { rows: PlantRow[] }) {
  const columns: Column<PlantRow>[] = [
    { id: "plant", header: "Plant", pinned: true, phone: 1, value: (r) => r.plant_name },
    ...oeeColumns<PlantRow>((r) => r.totals),
    { id: "trust", header: "Data", phone: 3, filter: "select", value: (r) => (r.trusted ? "Trusted" : "Not yet trusted"),
      cell: (r) => (
        <span data-plant-trusted={String(r.trusted)} title={r.trust_reasons.join("; ")}>
          <Badge tone={r.trusted ? "success" : "danger"}>{r.trusted ? "Trusted" : "Not yet trusted"}</Badge>
        </span>
      ) },
    { id: "lines", header: "Lines", numeric: true, value: (r) => r.lines },
    ...numberColumns<PlantRow>((r) => r.totals),
  ];
  return <DataTable tableId="company-overview" label="Plants of the company" noun={{ one: "plant", many: "plants" }} columns={columns}
    rows={rows} rowId={(r) => r.plant_id} rowHref={(r) => plantHref(r.plant_id)} csvName="company-overview" />;
}

export function TotalTiles({ totals, counted }: { totals: Totals; counted: string }) {
  return (
    <section aria-label="Totals" data-testid="rollup-totals" className="space-y-2">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="OEE" value={<span data-testid="total-oee">{pctText(totals.oee)}</span>}
          hint={`A ${pctText(totals.availability)} · P ${pctText(totals.performance)} · Q ${pctText(totals.quality)}`} />
        <Stat label="Downtime this week" value={minutesText(totals.downtime_minutes)} />
        <Stat label="Recovered by verified fixes" value={signedMinutes(totals.recovered_minutes)} />
        <Stat label="Overdue tickets" value={totals.overdue_tickets} tone={totals.overdue_tickets ? "danger" : undefined}
          hint={`${totals.open_tickets} open · ${totals.projects_at_risk} projects at risk`} />
      </div>
      <p className="text-xs text-ink-muted">
        Totals of {counted}, weighted by planned production time ({minutesText(totals.planned_minutes)}), never a plain average of
        percentages. Each line’s last finished week.
      </p>
    </section>
  );
}

export function Excluded({ title, items }: { title: string; items: { id: string; name: string; reasons: string[] }[] }) {
  if (!items.length) return null;
  return (
    <div role="note" data-testid="excluded-note" className="rounded-lg border border-line-strong bg-surface-sunken px-4 py-3 text-sm text-ink">
      <p className="font-semibold">{title}</p>
      <ul className="mt-1 list-disc pl-5 text-ink-muted">
        {items.map((i) => <li key={i.id}><span className="font-medium text-ink">{i.name}</span>: {i.reasons.join("; ")}</li>)}
      </ul>
    </div>
  );
}

export function WhereToHelp({ rows }: { rows: HelpRow[] }) {
  return (
    <Card data-testid="where-to-help">
      <CardHeader title="Where to help"
        subtitle="OEE down 3 points or more for 2 weeks, reason coverage under 80%, or more than 2 overdue tickets." />
      {rows.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No line meets any of these rules this week.</p> : (
        <ul className="divide-y divide-line">
          {rows.map((h) => (
            <li key={h.line_id} data-help-line={h.line_id} className="px-4 py-3 text-sm">
              <Link href={lineHref(h.line_id)} className="inline-flex min-h-11 items-center font-medium text-ink underline md:min-h-0">{h.line_name}</Link>
              <span className="text-ink-muted"> · {h.plant_name}</span> {!h.trusted && <Badge tone="danger">Data not yet trusted</Badge>}
              <ul className="mt-1 list-disc pl-5 text-ink-muted">{h.flags.map((f) => <li key={f.kind}>{f.reason}</li>)}</ul>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function BiggestLosses({ losses }: { losses: Losses }) {
  const list = (items: { label: string; minutes: number; lines: Losses["big_losses"][number]["lines"] }[]) => (
    <ol className="divide-y divide-line">
      {items.map((x) => (
        <li key={x.label} data-loss={x.label} className="px-4 py-2 text-sm">
          <div className="flex justify-between gap-3"><span className="font-medium text-ink">{x.label}</span>
            <span className="tabular-nums text-ink">{minutesText(x.minutes)}</span></div>
          <p className="text-xs text-ink-muted">{lineList(x.lines)}</p>
        </li>
      ))}
    </ol>
  );
  return (
    <Card data-testid="biggest-losses">
      <CardHeader title="Biggest losses" subtitle={`Stop minutes by the six big losses and by recorded reason: ${minutesText(losses.total_minutes)}.`} />
      {losses.big_losses.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No trusted stop minutes to show.</p> : (
        <div className="grid md:grid-cols-2 md:divide-x md:divide-line">
          <div><h3 className="px-4 pt-3 text-xs font-semibold text-ink-muted">Six big losses</h3>{list(losses.big_losses)}</div>
          <div><h3 className="px-4 pt-3 text-xs font-semibold text-ink-muted">Top reasons</h3>{list(losses.reasons)}</div>
        </div>
      )}
    </Card>
  );
}

/** Admins only: who may open the company view. Hidden for everyone else (the API refuses them). */
export function OperationsCard() {
  const loaded = useLoad(getOperations, []);
  const [saved, setSaved] = useState<OperationsPerson[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const people = saved ?? loaded.data;
  if (!people) return null;
  async function toggle(p: OperationsPerson) {
    setError(null);
    try { setSaved(await setOperations(p.user_id, !p.operations)); } catch (e) { setError(e); }
  }
  return (
    <Card data-testid="operations-card">
      <CardHeader title="Operations role" subtitle="Who sees this page and every plant. Owners and admins always can." />
      {error != null && <ErrorNotice error={error} />}
      <ul className="divide-y divide-line">
        {people.map((p) => (
          <li key={p.user_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
            <span className="text-ink">{p.name ?? `User ${p.user_id.slice(0, 8)}`} <span className="text-ink-muted">· {p.tenant_role}</span></span>
            {p.tenant_role === "owner" || p.tenant_role === "admin" ? <span className="text-xs text-ink-muted">Always has access</span> : (
              <Button className="min-h-11 md:min-h-0" aria-pressed={p.operations} onClick={() => toggle(p)}>
                {p.operations ? "Remove operations role" : "Give operations role"}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
