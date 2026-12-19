"use client";
import { useState } from "react";
import { cx } from "@/components/ui/primitives";
import type { MachineRisk, RiskBand, RiskScore } from "@/lib/types";
import { NamedTable } from "@/components/ui/named-table";

export const BANDS: RiskBand[] = ["critical", "high", "medium", "low"];

/** Risk bands borrow the lifecycle status colors so one palette means "how worried to be". */
const BAND_CLASS: Record<RiskBand, string> = {
  critical: "bg-status-discontinued-soft text-status-discontinued",
  high: "bg-status-eol-soft text-status-eol",
  medium: "bg-status-mature-soft text-status-mature",
  low: "bg-status-active-soft text-status-active",
};
const BAND_LABEL: Record<RiskBand, string> = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };

export const RISK_EXPLAINER =
  "Each device scores 0-100 from fixed points for machine criticality, lifecycle status, firmware age, spare coverage and downtime cost; the machine takes its highest device.";

export function BandBadge({ band, score }: { band: RiskBand; score?: number }) {
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium tabular-nums", BAND_CLASS[band])}>
      {score != null && <span className="font-semibold">{score}</span>}
      {score != null && <span aria-hidden>·</span>}
      {BAND_LABEL[band]}
    </span>
  );
}

/** Machine roll-up: band chips, max score and the top drivers, each expandable to its device's factors. */
export function RiskSummary({ machine, scores }: { machine: MachineRisk; scores: RiskScore[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const byName = new Map(scores.map((s) => [s.device_name, s]));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p className="text-sm text-ink">
          Highest device risk <BandBadge band={machine.band} score={machine.max_score} /> across {machine.device_count} devices
        </p>
        <ul className="flex flex-wrap gap-1.5" aria-label="Devices per risk band">
          {BANDS.map((b) => (
            <li key={b} className={cx("rounded px-2 py-0.5 text-xs font-medium tabular-nums", BAND_CLASS[b])}>
              {BAND_LABEL[b]}: {machine.counts[b] ?? 0}
            </li>
          ))}
        </ul>
      </div>
      <p className="text-xs text-ink-muted">{RISK_EXPLAINER}</p>
      {machine.top_drivers.length > 0 && (
        <div>
          <h3 className="mb-1.5 text-xs font-semibold text-ink-muted">Top drivers</h3>
          <ol className="divide-y divide-line overflow-hidden rounded-md border border-line">
            {machine.top_drivers.slice(0, 5).map((d, i) => {
              const dev = byName.get(d.device_name);
              const expanded = open === i;
              return (
                <li key={`${d.device_name}-${d.factor}-${i}`} className="bg-surface">
                  <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : i)}
                    className="flex min-h-10 w-full items-center gap-2 px-3 py-2 text-left hover:bg-surface-sunken">
                    <span aria-hidden className="text-ink-faint">{expanded ? "▾" : "▸"}</span>
                    <span className="font-medium text-ink">{d.device_name}</span>
                    <span className="text-ink-muted">{d.factor}</span>
                    <span className="ml-auto font-mono text-xs tabular-nums text-ink">+{d.points}</span>
                  </button>
                  {expanded && (
                    <div className="border-t border-line bg-surface-sunken px-3 py-2 text-sm">
                      <p className="text-ink">{d.reason}</p>
                      {dev && (
                        <NamedTable className="mt-2 w-full">
                          <caption className="text-left text-xs text-ink-muted">
                            {dev.device_name} (<span className="font-mono">{dev.catalog_number}</span>) scores {dev.score}
                          </caption>
                          <tbody>
                            {dev.factors.map((f) => (
                              <tr key={f.name} className="border-t border-line">
                                <td className="py-1 pr-2">{f.name}</td>
                                <td className="py-1 pr-2 font-mono tabular-nums">+{f.points}</td>
                                <td className="py-1 text-ink-muted">{f.reason}</td>
                              </tr>
                            ))}
                          </tbody>
                        </NamedTable>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}
      <p className="text-xs text-ink-faint">Rule-based score, weights {machine.weights_version}. Not an install decision.</p>
    </div>
  );
}
