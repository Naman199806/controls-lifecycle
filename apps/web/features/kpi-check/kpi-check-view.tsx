"use client";
/**
 * KPI check (brief 161): "how do I know your OEE is right?", answered inside Racklore. Every shift, the plant's own
 * number next to Racklore's, the inputs and the formula, with misses shown (never hidden).
 * Order (tidy pages): answer, KPI tiles (they pick the KPI), the scatter and what is independent, every shift.
 */
import { Fragment, useRef, useState } from "react";
import { Answer, Details } from "@/components/ui/page-parts";
import { Badge, Card, CardHeader, Table, Td, Th, cx } from "@/components/ui/primitives";
import { KpiScatter } from "./scatter";
import {
  KPI_LABEL, KPI_ORDER, answerText, answerTone, basisText, minutes, pct, points, sortedShifts, tile, tileText, value,
} from "./logic";
import type { KpiCheck, KpiCheckShift, KpiName } from "./types";

export function KpiCheckView({ data }: { data: KpiCheck }) {
  // A derived ideal cycle makes performance and OEE partly circular: open on the one independent KPI.
  const [kpi, setKpi] = useState<KpiName>(data.ideal_cycle_basis === "derived" ? "availability" : "oee");
  const [open, setOpen] = useState<string | null>(null);
  const [missesFirst, setMissesFirst] = useState(false);
  const table = useRef<HTMLDivElement>(null);
  const pick = (key: string) => {
    setOpen(key);
    requestAnimationFrame(() => table.current?.querySelector(`[data-shift-key="${CSS.escape(key)}"]`)?.scrollIntoView({ block: "center" }));
  };
  const rows = sortedShifts(data.shifts, kpi, missesFirst);
  return (
    <div className="space-y-6">
      <Answer tone={answerTone(data, kpi)} source={data.source}>{answerText(data, kpi)}</Answer>

      <section aria-label="Shifts within 2 points, per KPI" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {KPI_ORDER.map((k) => {
          const t = tile(data, k);
          const on = k === kpi;
          const share = t?.share_within;
          return (
            <button key={k} type="button" aria-pressed={on} onClick={() => setKpi(k)} data-kpi-tile={k}
              className={cx("rounded-lg border bg-surface px-4 py-3 text-left shadow-card transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                on ? "border-accent ring-1 ring-accent" : "border-line hover:border-line-strong")}>
              <div className="text-xs font-medium text-ink-muted">{KPI_LABEL[k]}</div>
              <div className="mt-1 flex items-baseline gap-1">
                <span className="text-2xl font-semibold tabular-nums text-ink">{t && t.compared ? `${t.within}/${t.compared}` : "—"}</span>
                {share != null && <span className="text-sm text-ink-muted">{Math.round(share * 100)}%</span>}
              </div>
              <div className="mt-0.5 text-xs text-ink-muted">{tileText(t, data.tolerance_points)}</div>
              {t && t.coverage_warnings > 0 && (k === "availability" || k === "performance") && <div className="mt-0.5 text-xs text-accent-strong">{t.coverage_warnings} with a coverage warning</div>}
            </button>
          );
        })}
      </section>

      {data.notes.length > 0 && (
        <ul aria-label="Notes" className="space-y-1 text-sm text-ink-muted">
          {data.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}

      {data.shifts.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,420px)_1fr]">
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-ink">{KPI_LABEL[kpi]}: plant against Racklore</h2>
            {data.has_plant_values
              ? <KpiScatter shifts={data.shifts} kpi={kpi} tolerance={data.tolerance_points} onPick={pick} />
              : <p className="text-sm text-ink-muted">No plant-reported values to plot. The table shows Racklore&apos;s values and formulas.</p>}
          </Card>
          <Card className="p-4" aria-label="What is independent">
            <h2 className="text-sm font-semibold text-ink">What this check proves</h2>
            <p className="mt-1 text-xs text-ink-muted">{basisText(data.ideal_cycle_basis)}.</p>
            <dl className="mt-3 space-y-3 text-sm">
              {(["availability", "performance", "quality"] as const).map((k) => (
                <div key={k}>
                  <dt className="font-medium text-ink">{KPI_LABEL[k]}{k === "performance" ? " and OEE" : ""}</dt>
                  <dd className="text-ink-muted">{data.independence[k]}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-xs text-ink-faint">A shift within {data.tolerance_points} percentage points counts as agreeing. Misses stay in the list.</p>
          </Card>
        </div>
      )}

      {data.shifts.length > 0 && (
        <Card>
          <CardHeader title="Every shift" subtitle={`${KPI_LABEL[kpi]} per shift. Pick a shift to see its inputs and formulas.`}
            actions={
              <label className="flex items-center gap-2 text-sm text-ink-muted">
                <input type="checkbox" checked={missesFirst} onChange={(e) => setMissesFirst(e.target.checked)} />
                Misses first
              </label>
            } />
          <div ref={table}>
            <Table aria-label="Every shift">
              <thead>
                <tr>
                  <Th>Shift</Th>
                  <Th className="text-right">Plant</Th>
                  <Th className="text-right">Racklore</Th>
                  <Th className="text-right">Difference</Th>
                  <Th>Within {data.tolerance_points} pts</Th>
                  <Th className="text-right">Stops logged</Th>
                  <Th>Check</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => <ShiftRow key={s.key} shift={s} kpi={kpi} open={open === s.key}
                  onToggle={() => setOpen(open === s.key ? null : s.key)} />)}
              </tbody>
            </Table>
          </div>
        </Card>
      )}

      <Details summary="How the numbers are made" hint={`${data.data.runs} shifts · ${data.data.events} stops read`}>
        <p className="text-sm text-ink-muted">Racklore computes each KPI with fixed rules from the imported counts and stop log; the plant&apos;s values are only shown beside them, never used to compute Racklore&apos;s.
          Planned stops shorten planned production time; every other stop is a loss. {data.normal_period_minutes != null && <>A normal shift on this line is {minutes(data.normal_period_minutes)} of planned production time (the median); a coverage warning needs a shift over 1.5 times that whose stops span less than 60% of it.</>}</p>
        <p className="text-xs text-ink-faint">{data.source}</p>
      </Details>
    </div>
  );
}

function ShiftRow({ shift, kpi, open, onToggle }: { shift: KpiCheckShift; kpi: KpiName; open: boolean; onToggle: () => void }) {
  const v = value(shift, kpi);
  const miss = v?.within_tolerance === false;
  return (
    <Fragment>
      <tr data-shift-key={shift.key} className={cx(open && "bg-surface-sunken")}>
        <Td>
          <button type="button" aria-expanded={open} onClick={onToggle}
            className="min-h-10 whitespace-nowrap text-left font-medium text-ink underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
            {shift.label}
          </button>
        </Td>
        <Td className="text-right tabular-nums">{pct(v?.plant)}</Td>
        <Td className="text-right tabular-nums">{pct(v?.racklore)}</Td>
        <Td className={cx("text-right tabular-nums", miss && "font-semibold text-danger")}>{points(v?.difference_points)}</Td>
        <Td>{v?.within_tolerance == null ? <span className="text-ink-faint">—</span> : miss ? <Badge tone="danger">Miss</Badge> : <Badge tone="success">Yes</Badge>}</Td>
        <Td className="text-right tabular-nums">{shift.stops_logged}</Td>
        <Td>{shift.coverage_warning ? <Badge tone="accent">Stops may be missing</Badge> : <span className="text-ink-faint">—</span>}</Td>
      </tr>
      {open && (
        <tr>
          <td colSpan={7} className="border-b border-line bg-surface-sunken px-3 py-3">
            {/* On a phone the table scrolls sideways: keep the detail in view at the screen's width. */}
            <div className="sticky left-3 w-[calc(100vw-3.5rem)] md:static md:w-auto">
              <ShiftDetail shift={shift} />
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}

function ShiftDetail({ shift }: { shift: KpiCheckShift }) {
  const i = shift.inputs;
  const inputs: [string, string][] = [
    ["Period", minutes(i.period_minutes)],
    ["Planned stops (not a loss)", minutes(i.planned_downtime_minutes)],
    ["Planned production time", minutes(i.planned_production_minutes)],
    ["Stops counted as a loss", minutes(i.unplanned_downtime_minutes)],
    ["Run time", minutes(i.run_minutes)],
    ["Ideal output time", minutes(i.ideal_output_minutes)],
    ["Good / total", `${i.good_count.toLocaleString("en-US")} / ${i.total_count.toLocaleString("en-US")}`],
    ["Stops logged", `${shift.stops_logged}${shift.first_stop && shift.last_stop_end ? ` (${shift.first_stop.slice(11, 16)} to ${shift.last_stop_end.slice(11, 16)} UTC)` : ""}`],
  ];
  return (
    <section aria-label={`Shift ${shift.label}: inputs and formulas`} className="grid gap-4 md:grid-cols-[minmax(0,320px)_1fr]">
      <div>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Inputs</h3>
        <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
          {inputs.map(([k, val]) => (
            <Fragment key={k}><dt className="text-ink-muted">{k}</dt><dd className="text-right tabular-nums text-ink">{val}</dd></Fragment>
          ))}
        </dl>
        <p className="mt-2 text-xs text-ink-faint">From {shift.ref}{shift.ideal_cycle_basis ? ` · ideal cycle ${shift.ideal_cycle_basis}` : ""}</p>
      </div>
      <div>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Plant and Racklore</h3>
        <ul className="mt-2 space-y-2 text-sm">
          {KPI_ORDER.map((k) => {
            const v = value(shift, k);
            return (
              <li key={k}>
                <div className="flex flex-wrap items-baseline gap-x-3">
                  <span className="font-medium text-ink">{KPI_LABEL[k]}</span>
                  <span className="tabular-nums text-ink-muted">plant {pct(v?.plant)} · Racklore {pct(v?.racklore)} · {points(v?.difference_points)}</span>
                  {v?.within_tolerance === false && <Badge tone="danger">Miss</Badge>}
                </div>
                <code className="block whitespace-pre-wrap break-words font-mono text-xs text-ink">{shift.formula[k]}</code>
              </li>
            );
          })}
          <li><code className="block whitespace-pre-wrap break-words font-mono text-xs text-ink-muted">{shift.formula.planned_production_time}</code></li>
        </ul>
        {shift.coverage_warning && <p className="mt-3 text-sm text-accent-strong">Coverage warning: {shift.coverage_warning}.</p>}
        {shift.warnings.map((w) => <p key={w} className="mt-1 text-sm text-ink-muted">{w}</p>)}
      </div>
    </section>
  );
}
