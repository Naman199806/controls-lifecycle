/** Small chart pieces for the simulation screen: a P10-P50-P90 range on a shared axis, and per-station time bars.
 *  Layout only; the numbers come from the API. */
import { cx } from "@/components/ui/primitives";
import { ratioText } from "@/features/metric-source/format";
import { rangePositions, stationBars, type StationBar } from "./logic";
import type { Stat, StationStats } from "./types";

/** One labelled range: a band from P10 to P90 with a tick at the median. */
export function RangeBar({ label, stat, axis, tone }: { label: string; stat: Stat; axis: [number, number];
  tone: "muted" | "accent" }) {
  const p = rangePositions(stat, axis[0], axis[1]);
  return (
    <div className="grid grid-cols-[72px_1fr_auto] items-center gap-3 text-sm">
      <span className="text-xs font-medium text-ink-muted">{label}</span>
      <div className="relative h-6 rounded bg-surface-sunken" role="img"
        aria-label={`${label}: median ${ratioText(stat.p50)}, P10 ${ratioText(stat.p10)} to P90 ${ratioText(stat.p90)}`}>
        <div className={cx("absolute inset-y-1.5 rounded-sm", tone === "accent" ? "bg-accent/35" : "bg-ink-faint/35")}
          style={{ left: `${p.left}%`, width: `${Math.max(p.right - p.left, 0.6)}%` }} />
        <div className={cx("absolute inset-y-0.5 w-0.5 rounded", tone === "accent" ? "bg-accent-strong" : "bg-ink-muted")}
          style={{ left: `calc(${p.mid}% - 1px)` }} />
      </div>
      <span className="w-40 text-right tabular-nums">
        <span className="font-semibold text-ink">{ratioText(stat.p50)}</span>
        <span className="text-xs text-ink-faint"> ({ratioText(stat.p10)}–{ratioText(stat.p90)})</span>
      </span>
    </div>
  );
}

export function AxisTicks({ axis }: { axis: [number, number] }) {
  return (
    <div className="grid grid-cols-[72px_1fr_auto] gap-3 text-xs tabular-nums text-ink-faint">
      <span />
      <div className="flex justify-between"><span>{ratioText(axis[0])}</span><span>{ratioText(axis[1])}</span></div>
      <span className="w-40" />
    </div>
  );
}

const SEGMENTS: { key: keyof Pick<StationBar, "working" | "down" | "starved" | "blocked">; label: string; cls: string }[] = [
  { key: "working", label: "Working", cls: "bg-success" },
  { key: "down", label: "Down", cls: "bg-danger" },
  { key: "starved", label: "Starved", cls: "bg-info" },
  { key: "blocked", label: "Blocked", cls: "bg-line-strong" },
];

export function StationLegend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
      {SEGMENTS.map((s) => (
        <li key={s.key} className="flex items-center gap-1.5"><span className={cx("h-2.5 w-2.5 rounded-sm", s.cls)} />{s.label}</li>
      ))}
    </ul>
  );
}

/** Time split per station, before and after, one pair of bars per station. The bottleneck is named in text. */
export function StationCompare({ before, after, beforeKey, afterKey }: { before: StationStats[]; after: StationStats[];
  beforeKey: string; afterKey: string }) {
  const b = stationBars(before, beforeKey);
  const a = new Map(stationBars(after, afterKey).map((x) => [x.key, x]));
  return (
    <div className="space-y-3">
      {b.map((row) => {
        const next = a.get(row.key);
        return (
          <div key={row.key}>
            <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2 text-sm">
              <span className="font-medium text-ink">{row.name}</span>
              <span className="text-xs text-ink-muted">
                {row.bottleneck && <span className="font-medium text-ink">Bottleneck now</span>}
                {row.bottleneck && next?.bottleneck && " · "}
                {next?.bottleneck && <span className="font-medium text-accent-strong">Bottleneck after</span>}
              </span>
            </div>
            <Bar row={row} label="Now" />
            {next && <Bar row={next} label="After" />}
          </div>
        );
      })}
    </div>
  );
}

function Bar({ row, label }: { row: StationBar; label: string }) {
  const text = SEGMENTS.map((s) => `${s.label.toLowerCase()} ${ratioText(row[s.key])}`).join(", ");
  return (
    <div className="mb-1 grid grid-cols-[44px_1fr_44px] items-center gap-2">
      <span className="text-xs text-ink-faint">{label}</span>
      <div className="flex h-3 overflow-hidden rounded-sm bg-surface-sunken" role="img" aria-label={`${row.name} ${label}: ${text}`}>
        {SEGMENTS.map((s) => (
          <div key={s.key} className={s.cls} style={{ width: `${row[s.key] * 100}%` }} title={`${s.label} ${ratioText(row[s.key])}`} />
        ))}
      </div>
      <span className="text-right text-xs tabular-nums text-ink-muted">{ratioText(row.working)}</span>
    </div>
  );
}
