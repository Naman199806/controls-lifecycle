"use client";
/** The Results panel (brief 184): the answer in one sentence, one chart (downtime minutes per day, baseline beside
 *  pilot, the pilot start marked), MTTR and stops under it, the "Is this fair?" box with every check shown, and the
 *  stops behind any day or number. Display only: every value comes from `rules.impact` through the API (or its
 *  tested mirror in the offline demo). Nothing here writes anywhere. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { Badge, cx } from "@/components/ui/primitives";
import { CHECK_LABEL, minutesText } from "./logic";
import { checkWord, type ResultsView, type ResultStop } from "./results-view";
import { NamedTable } from "@/components/ui/named-table";

type Pick = { title: string; match: (s: ResultStop) => boolean };

const W = 640, H = 140, LEFT = 4, BOTTOM = 4, TOP = 6, GAP = 14;
const dayLabel = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

function Chart({ view, onDay, picked }: { view: ResultsView; onDay: (day: string) => void; picked: string | null }) {
  const days = view.days;
  const top = Math.max(1, ...days.map((d) => d.minutes));
  const bw = (W - LEFT - GAP - 4) / Math.max(days.length, 1);
  const base = days.filter((d) => d.window === "baseline").length;
  const x = (i: number) => LEFT + i * bw + (i >= base ? GAP : 0);
  const h = (m: number) => ((H - BOTTOM - TOP) * m) / top;
  const mark = x(base) - GAP / 2;
  return (
    <div>
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="group" aria-label="Downtime minutes per day, baseline and pilot side by side" data-testid="results-chart">
      <line x1={LEFT} x2={W - 4} y1={H - BOTTOM} y2={H - BOTTOM} className="stroke-line" />
      {days.map((d, i) => {
        const label = `${dayLabel(d.day)} (${d.window}): ${minutesText(d.minutes)} minutes, ${d.stops} stop${d.stops === 1 ? "" : "s"}`;
        const on = picked === d.day;
        return (
          <g key={d.day} role="button" tabIndex={0} aria-label={label} aria-pressed={on} data-day={d.day} className="cursor-pointer outline-none focus-visible:[&>rect:last-child]:stroke-accent-strong"
            onClick={() => onDay(d.day)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onDay(d.day); } }}>
            <title>{label}</title>
            <rect x={x(i)} y={H - BOTTOM - h(d.minutes)} width={Math.max(bw - 0.8, 1)} height={h(d.minutes)}
              className={cx(d.window === "pilot" ? "fill-accent" : "fill-ink-faint", on && "opacity-70")} />
            <rect x={x(i)} y={TOP} width={Math.max(bw - 0.8, 1)} height={H - BOTTOM - TOP} fill="transparent" strokeWidth={1.5} className="stroke-transparent" />
          </g>
        );
      })}
      <line x1={mark} x2={mark} y1={TOP} y2={H - BOTTOM} className="stroke-accent-strong" strokeDasharray="3 3"><title>Pilot starts {dayLabel(view.pilot_start)}</title></line>
    </svg>
    <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-muted" data-testid="results-legend">
      <span><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-ink-faint align-middle" />Baseline {dayLabel(view.impact.baseline.start)} to {dayLabel(view.impact.baseline.end)}</span>
      <span><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-accent align-middle" />Pilot {dayLabel(view.pilot_start)} to {dayLabel(view.impact.pilot.end)}</span>
      <span className="font-medium text-accent-strong">Pilot starts {dayLabel(view.pilot_start)} (dashed line)</span>
      <span>Tallest day: {top} min</span>
    </p>
    </div>
  );
}

function StopsTable({ rows, title, cut }: { rows: ResultStop[]; title: string; cut: number }) {
  return (
    <section aria-label="Stops behind this number" data-testid="results-stops" className="rounded-md border border-line">
      <h3 className="border-b border-line px-3 py-2 text-xs font-semibold text-ink">Stops behind: {title} <span className="font-normal text-ink-muted">({rows.length})</span></h3>
      {rows.length === 0 ? <p className="px-3 py-2 text-sm text-ink-muted">No counted stops here.</p> : (
        <div className="overflow-x-auto">
          <NamedTable className="w-full text-left text-sm">
            <thead className="text-xs text-ink-muted"><tr><th className="px-3 py-1.5 font-medium">Day</th><th className="px-3 py-1.5 font-medium">Machine</th><th className="px-3 py-1.5 font-medium">Reason</th><th className="px-3 py-1.5 text-right font-medium">Minutes</th><th className="px-3 py-1.5 font-medium"><span className="sr-only">Open</span></th></tr></thead>
            <tbody className="divide-y divide-line">
              {rows.map((s, i) => (
                <tr key={`${s.ref}-${i}`}>
                  <td className="whitespace-nowrap px-3 py-1.5 tabular-nums">{dayLabel(s.day)}</td>
                  <td className="px-3 py-1.5">{s.machine ?? "-"}</td>
                  <td className="px-3 py-1.5">{s.reason ?? "-"}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{minutesText(s.minutes)}</td>
                  <td className="px-3 py-1.5">{s.href ? <Link className="font-medium text-accent-strong hover:underline" href={s.href} aria-label={`Open the stop: ${s.machine ?? "machine"}, ${dayLabel(s.day)}`}>Open</Link> : <span className="text-ink-faint">{s.ref}</span>}</td>
                </tr>
              ))}
            </tbody>
          </NamedTable>
        </div>
      )}
      {cut > 0 && <p className="border-t border-line px-3 py-2 text-xs text-ink-muted">{cut} older stops are not listed here; every number above still counts them.</p>}
    </section>
  );
}

function NumberButton({ label, value, onClick, on }: { label: string; value: string; onClick: () => void; on: boolean }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on} aria-label={`${label} ${value}. Show the stops behind it`}
      className={cx("min-h-11 rounded-md border px-3 py-1.5 text-left text-sm md:min-h-0", on ? "border-accent bg-accent-soft" : "border-line hover:bg-surface-sunken")}>
      <span className="block text-xs text-ink-muted">{label}</span>{" "}
      <span className="font-semibold tabular-nums text-ink">{value}</span>
    </button>
  );
}

export function ResultsPanel({ view }: { view: ResultsView }) {
  const r = view.impact;
  const [pick, setPick] = useState<(Pick & { key: string }) | null>(null);
  const rows = useMemo(() => (pick ? view.stops.filter(pick.match) : []), [pick, view.stops]);
  const choose = (key: string, p: Pick) => setPick((cur) => (cur?.key === key ? null : { key, ...p }));
  const warn = r.checks.filter((c) => !c.ok).length;
  const ok = r.status === "ok";
  return (
    <section aria-label="Pilot result" data-testid="results-panel" className="space-y-4 px-4 py-4">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          {view.sample && <Badge tone="info">Sample data</Badge>}
          <span className="text-xs text-ink-muted">{view.plant_name} · baseline {dayLabel(r.baseline.start)} to {dayLabel(r.baseline.end)}, pilot {dayLabel(r.pilot.start)} to {dayLabel(r.pilot.end)}</span>
        </div>
        <p className="text-lg font-semibold text-ink" data-testid="results-answer">{view.answer}</p>
      </div>

      {ok && (
        <div className="space-y-3">
          <Chart view={view} picked={pick?.key.startsWith("day:") ? pick.key.slice(4) : null}
            onDay={(day) => choose(`day:${day}`, { title: dayLabel(day), match: (s) => s.day === day })} />
          <div className="flex flex-wrap gap-2" aria-label="MTTR and stops">
            <NumberButton label="MTTR before" value={`${minutesText(r.baseline.mttr_minutes)} min`} on={pick?.key === "mttr-b"} onClick={() => choose("mttr-b", { title: "MTTR before the pilot", match: (s) => s.window === "baseline" })} />
            <NumberButton label="MTTR in the pilot" value={`${minutesText(r.pilot.mttr_minutes)} min`} on={pick?.key === "mttr-p"} onClick={() => choose("mttr-p", { title: "MTTR in the pilot", match: (s) => s.window === "pilot" })} />
            <NumberButton label="Stops before" value={`${r.baseline.stops}`} on={pick?.key === "stops-b"} onClick={() => choose("stops-b", { title: "stops before the pilot", match: (s) => s.window === "baseline" })} />
            <NumberButton label="Stops in the pilot" value={`${r.pilot.stops}`} on={pick?.key === "stops-p"} onClick={() => choose("stops-p", { title: "stops in the pilot", match: (s) => s.window === "pilot" })} />
          </div>
        </div>
      )}

      <section aria-label="Is this fair?" data-testid="results-fairness" className="rounded-md border border-line">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
          <h3 className="text-sm font-semibold text-ink">Is this fair?</h3>
          <Badge tone={warn ? "danger" : "success"}>{warn ? `${warn} warning${warn === 1 ? "" : "s"}` : "All checks passed"}</Badge>
        </div>
        <ul className="divide-y divide-line">
          {r.checks.map((c) => (
            <li key={c.key} data-check={c.key} className="flex flex-wrap items-start gap-2 px-3 py-2 text-sm">
              <Badge tone={c.ok ? "success" : "danger"}>{checkWord(c.ok)}</Badge>
              <span className="min-w-0 flex-1 basis-64"><span className="font-medium text-ink">{CHECK_LABEL[c.key] ?? c.key}.</span> <span className="text-ink-muted">{c.message}</span></span>
            </li>
          ))}
        </ul>
        <p className="border-t border-line px-3 py-2 text-xs text-ink-muted">Rule {r.method_version}, the same everywhere Racklore shows MTTR, repeat stops or recovered minutes. Numbers come from a fixed rule, not from AI.</p>
      </section>

      {pick && <StopsTable rows={rows} title={pick.title} cut={view.stops_cut} />}
      {!pick && ok && <p className="text-xs text-ink-muted">Click a day on the chart or a number above to see the stops behind it.</p>}
    </section>
  );
}
