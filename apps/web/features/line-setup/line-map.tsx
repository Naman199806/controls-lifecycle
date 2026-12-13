"use client";
/**
 * Line map (brief 196): stations left to right in flow order, their machines stacked under each, the bottleneck
 * highlighted. Plain SVG, no library. Shown on the line overview and in Setup. It shows what was set up; it decides
 * nothing. A list under the picture says the same in words (screen readers, small phones).
 */
import Link from "next/link";
import { mapLayout } from "./logic";
import type { SetupStation } from "./types";

export function LineMap({ stations, label = "Line map" }: { stations: SetupStation[]; label?: string }) {
  if (stations.length === 0) return null;
  const L = mapLayout(stations);
  const bottleneck = stations.find((s) => s.is_bottleneck);
  const summary = stations.map((s) => `${s.name}${s.is_bottleneck ? " (bottleneck)" : ""}: ${s.machines.length ? s.machines.map((m) => m.name).join(", ") : "no machines yet"}`).join("; ");
  return (
    <figure className="m-0" data-testid="line-map">
      <div className="overflow-x-auto rounded-md border border-line bg-surface" tabIndex={0} aria-label={`${label}, scroll sideways`}>
        <svg role="img" aria-label={`${label}. Flow: ${summary}`} width={L.width} height={L.height} viewBox={`0 0 ${L.width} ${L.height}`} className="block max-w-none">
          <defs>
            <marker id="lm-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0 0 L8 4 L0 8 z" fill="currentColor" className="text-ink-muted" />
            </marker>
          </defs>
          {L.arrows.map((a, i) => <line key={i} x1={a.x1 + 2} x2={a.x2 - 2} y1={a.y} y2={a.y} stroke="currentColor" strokeWidth={1.5} markerEnd="url(#lm-arrow)" className="text-ink-muted" />)}
          {L.nodes.map((n) => (
            <g key={n.id} data-station={n.name} data-bottleneck={n.bottleneck ? "true" : "false"}>
              <rect x={n.x} y={n.y} width={n.w} height={n.h} rx={8}
                className={n.bottleneck ? "fill-accent-soft stroke-accent-strong" : "fill-surface-sunken stroke-line-strong"} strokeWidth={n.bottleneck ? 2.5 : 1} />
              <text x={n.x + 10} y={n.y + 21} className="fill-ink text-[13px] font-semibold">{clip(n.name, 17)}</text>
              {n.bottleneck && <text x={n.x + n.w - 8} y={n.y + 21} textAnchor="end" className="fill-accent-strong text-[10px] font-semibold uppercase">Bottleneck</text>}
              {n.machines.map((m) => (
                <g key={m.id}>
                  <rect x={m.x} y={m.y} width={m.w} height={m.h} rx={5} className="fill-surface stroke-line" />
                  <text x={m.x + 8} y={m.y + 17} className="fill-ink text-[12px]">{clip(m.name, 19)}</text>
                </g>
              ))}
              {n.buffer != null && n.buffer > 0 && <text x={n.x + n.w + 22} y={n.y + 52} textAnchor="middle" className="fill-ink-muted text-[10px]">buffer {n.buffer}</text>}
            </g>
          ))}
        </svg>
      </div>
      <figcaption className="mt-1 text-xs text-ink-muted">
        {stations.length} {stations.length === 1 ? "station" : "stations"}, {stations.reduce((n, s) => n + s.machines.length, 0)} machines
        {bottleneck ? `. The bottleneck is ${bottleneck.name}.` : ". No bottleneck marked yet."}
      </figcaption>
    </figure>
  );
}

function clip(s: string, n: number) { return s.length > n ? `${s.slice(0, n - 1)}…` : s; }

export function EditMapLink({ lineId }: { lineId: string }) {
  return <Link className="text-sm font-medium text-accent hover:underline" href={`/lines/${encodeURIComponent(lineId)}/setup?step=2`}>Edit in Setup</Link>;
}
