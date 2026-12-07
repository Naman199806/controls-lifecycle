import { cx } from "@/components/ui/primitives";
import type { Match } from "@/lib/types";

const CHIP = "inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium";

/** Qty on the shelf for a device, from the deterministic spare matcher. Text carries the meaning, color repeats it. */
export function SparesCell({ m }: { m?: Match }) {
  if (!m) return <span className="text-ink-faint">—</span>;
  if (m.match_type === "exact") {
    return (
      <span className={cx(CHIP, "whitespace-nowrap bg-success-soft text-success tabular-nums")}>
        {m.qty_available} in stock{m.bins.length ? `, ${m.bins.join(", ")}` : ""}
      </span>
    );
  }
  if (m.match_type === "series_mismatch") {
    return <span className={cx(CHIP, "bg-status-eol-soft text-status-eol")}>Series mismatch: has /{m.mismatch_series.join(", /")}, not a valid spare</span>;
  }
  return <span className={cx(CHIP, "bg-danger-soft font-semibold text-danger")}>No spare</span>;
}
