import { cx } from "@/components/ui/primitives";
import type { StatusCounts } from "./lifecycle";
import { atRiskShare } from "./lifecycle";

/** Small stacked bar: share of Discontinued and End of Life devices, with a text summary. */
export function StatusBar({ counts, className }: { counts: StatusCounts; className?: string }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const pct = (n: number) => (total ? (n / total) * 100 : 0);
  const share = Math.round(atRiskShare(counts) * 100);
  return (
    <div className={cx("space-y-1", className)}>
      <div className="flex h-1.5 overflow-hidden rounded-full bg-surface-sunken" role="img"
        aria-label={`${counts.discontinued} discontinued, ${counts.end_of_life} end of life, of ${total} devices`}>
        <div className="bg-status-discontinued" style={{ width: `${pct(counts.discontinued)}%` }} />
        <div className="bg-status-eol" style={{ width: `${pct(counts.end_of_life)}%` }} />
      </div>
      <p className="text-xs text-ink-muted tabular-nums">
        {total === 0 ? "No devices yet" : <><span className="font-medium text-ink">{share}%</span> End of Life or Discontinued</>}
      </p>
    </div>
  );
}
