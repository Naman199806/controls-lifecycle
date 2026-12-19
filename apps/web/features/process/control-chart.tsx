"use client";
/** Individuals control chart: one series (the parameter), centre line, 3-sigma control limits (dashed),
 *  spec limits (solid, danger), flagged samples as markers. Hover shows a crosshair and the nearest sample.
 *  Promote to components/ui if another screen needs a time-series chart. */
import { useMemo, useRef, useState } from "react";
import { fmtNum, fmtTime, nearestIndex, withUnit, yScale } from "./logic";
import type { ProcessChart } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const W = 760, H = 280;
const PAD = { l: 56, r: 92, t: 12, b: 28 };

function timeTicks(t0: number, t1: number, n = 5): number[] {
  if (t1 <= t0) return [t0];
  return Array.from({ length: n }, (_, i) => t0 + ((t1 - t0) * i) / (n - 1));
}

function fmtTick(ms: number, spanMs: number): string {
  const d = new Date(ms);
  return spanMs > 2 * 86_400_000
    ? d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })
    : d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
}

export function ControlChart({ chart }: { chart: ProcessChart }) {
  const { points, limits, spec, parameter } = chart;
  const unit = parameter.unit;
  const times = useMemo(() => points.map((p) => new Date(p.ts).getTime()), [points]);
  const scale = useMemo(() => yScale(points.map((p) => p.value),
    [limits?.ucl, limits?.lcl, spec?.lsl, spec?.usl]), [points, limits, spec]);
  const [hover, setHover] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  if (points.length === 0) return <p className="px-4 py-6 text-sm text-ink-muted">No samples yet for this parameter.</p>;

  const t0 = times[0], t1 = times[times.length - 1], span = Math.max(1, t1 - t0);
  const pw = W - PAD.l - PAD.r, ph = H - PAD.t - PAD.b;
  const x = (t: number) => PAD.l + ((t - t0) / span) * pw;
  const y = (v: number) => PAD.t + (1 - (v - scale.min) / (scale.max - scale.min)) * ph;
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(times[i]).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  const lines: { v: number; label: string; kind: "center" | "control" | "spec" | "target" }[] = [];
  if (limits) {
    lines.push({ v: limits.center, label: "CL", kind: "center" });
    lines.push({ v: limits.ucl, label: "UCL", kind: "control" }, { v: limits.lcl, label: "LCL", kind: "control" });
  }
  if (spec?.usl != null) lines.push({ v: spec.usl, label: "USL", kind: "spec" });
  if (spec?.lsl != null) lines.push({ v: spec.lsl, label: "LSL", kind: "spec" });
  const flaggedCount = points.filter((p) => p.flagged).length;
  const hp = hover != null ? points[hover] : null;

  function onMove(e: React.PointerEvent<SVGSVGElement>) {
    const box = svgRef.current?.getBoundingClientRect();
    if (!box) return;
    const px = ((e.clientX - box.left) / box.width) * W;
    setHover(nearestIndex(times, (px - PAD.l) / pw));
  }

  return (
    <figure className="m-0">
      <div className="relative">
        <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="h-auto w-full touch-none select-none" role="img"
          aria-label={`Control chart of ${parameter.name}: ${points.length} samples shown${limits ? `, centre ${fmtNum(limits.center)}, UCL ${fmtNum(limits.ucl)}, LCL ${fmtNum(limits.lcl)}` : ""}${spec?.usl != null ? `, USL ${fmtNum(spec.usl)}` : ""}${spec?.lsl != null ? `, LSL ${fmtNum(spec.lsl)}` : ""}, ${flaggedCount} flagged samples`}
          onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
          {scale.ticks.map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="stroke-line" strokeWidth={1} />
              <text x={PAD.l - 8} y={y(v)} dy="0.32em" textAnchor="end" className="fill-ink-muted text-xs tabular-nums">{fmtNum(v)}</text>
            </g>
          ))}
          {timeTicks(t0, t1).map((t) => (
            <text key={t} x={x(t)} y={H - 8} textAnchor="middle" className="fill-ink-muted text-xs tabular-nums">{fmtTick(t, span)}</text>
          ))}
          {lines.map((l) => (
            <g key={l.label}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(l.v)} y2={y(l.v)} strokeWidth={l.kind === "spec" ? 1.5 : 1}
                strokeDasharray={l.kind === "control" ? "5 4" : l.kind === "center" ? "2 3" : undefined}
                className={l.kind === "spec" ? "stroke-danger" : "stroke-ink-faint"} />
              <text x={W - PAD.r + 6} y={y(l.v)} dy="0.32em" className={l.kind === "spec" ? "fill-danger text-xs font-medium" : "fill-ink-muted text-xs"}>
                {l.label} {fmtNum(l.v)}
              </text>
            </g>
          ))}
          <path d={path} fill="none" className="stroke-info" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {points.map((p, i) => p.flagged ? (
            <circle key={p.ts} cx={x(times[i])} cy={y(p.value)} r={4} className="fill-danger stroke-surface" strokeWidth={2} />
          ) : null)}
          {hp && hover != null && (
            <g pointerEvents="none">
              <line x1={x(times[hover])} x2={x(times[hover])} y1={PAD.t} y2={H - PAD.b} className="stroke-ink-muted" strokeWidth={1} />
              <circle cx={x(times[hover])} cy={y(hp.value)} r={5} className={hp.flagged ? "fill-danger stroke-surface" : "fill-info stroke-surface"} strokeWidth={2} />
            </g>
          )}
        </svg>
        {hp && hover != null && (
          <div className="pointer-events-none absolute top-2 rounded-md border border-line bg-surface px-2 py-1 text-xs shadow-pop"
            style={{ left: `${Math.min(70, Math.max(2, (x(times[hover]) / W) * 100))}%` }}>
            <div className="font-medium tabular-nums text-ink">{withUnit(hp.value, unit)}</div>
            <div className="text-ink-muted">{fmtTime(hp.ts)}</div>
            {hp.flagged && <div className="font-medium text-danger">Flagged by a rule</div>}
          </div>
        )}
      </div>
      <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
        <span className="inline-flex items-center gap-1.5"><span aria-hidden className="inline-block h-0.5 w-4 bg-info" />{parameter.name}{unit ? ` (${unit})` : ""}</span>
        {limits && <span className="inline-flex items-center gap-1.5"><span aria-hidden className="inline-block w-4 border-t border-dashed border-ink-faint" />Control limits (3 sigma)</span>}
        {spec && <span className="inline-flex items-center gap-1.5"><span aria-hidden className="inline-block h-0.5 w-4 bg-danger" />Spec limits</span>}
        {flaggedCount > 0 && <span className="inline-flex items-center gap-1.5"><span aria-hidden className="inline-block h-2 w-2 rounded-full bg-danger" />Flagged sample</span>}
        {chart.downsampled && <span>Showing {points.length} of {chart.total_samples.toLocaleString("en-US")} samples (spikes and flagged samples kept)</span>}
      </figcaption>
      <details className="mt-2 text-xs">
        <summary className="inline-flex min-h-10 cursor-pointer items-center text-ink-muted md:min-h-0">Show the samples as a table</summary>
        <div className="mt-2 max-h-64 overflow-auto rounded-md border border-line">
          <NamedTable className="w-full text-left tabular-nums">
            <thead className="sticky top-0 bg-surface-sunken"><tr><th className="px-2 py-1 font-medium">Time (UTC)</th><th className="px-2 py-1 font-medium">Value</th><th className="px-2 py-1 font-medium">Flagged</th></tr></thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.ts} className="border-t border-line"><td className="px-2 py-1">{fmtTime(p.ts)}</td><td className="px-2 py-1">{withUnit(p.value, unit)}</td><td className="px-2 py-1">{p.flagged ? "Yes" : ""}</td></tr>
              ))}
            </tbody>
          </NamedTable>
        </div>
      </details>
    </figure>
  );
}
