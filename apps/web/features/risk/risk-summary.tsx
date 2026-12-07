"use client";
import { useState } from "react";
import type { MachineRisk, RiskBand, RiskScore } from "@/lib/types";

export const BANDS: RiskBand[] = ["critical", "high", "medium", "low"];

const BAND_CLASS: Record<RiskBand, string> = {
  critical: "border-red-700 bg-red-100 text-red-900",
  high: "border-orange-600 bg-orange-100 text-orange-900",
  medium: "border-amber-500 bg-amber-50 text-amber-900",
  low: "border-emerald-600 bg-emerald-50 text-emerald-900",
};

export function BandBadge({ band, score }: { band: RiskBand; score?: number }) {
  return (
    <span className={`inline-block border px-1.5 text-xs font-medium ${BAND_CLASS[band]}`}>
      {score != null ? `${score} · ` : ""}{band}
    </span>
  );
}

/** Machine roll-up: band chips, max score and the top drivers, each expandable to its device's factors. */
export function RiskSummary({ machine, scores }: { machine: MachineRisk; scores: RiskScore[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const byName = new Map(scores.map((s) => [s.device_name, s]));
  return (
    <div className="space-y-2">
      <p>
        Highest device risk <BandBadge band={machine.band} score={machine.max_score} /> across {machine.device_count} devices
      </p>
      <ul className="flex flex-wrap gap-2" aria-label="Devices per risk band">
        {BANDS.map((b) => (
          <li key={b} className={`border px-2 py-0.5 text-sm ${BAND_CLASS[b]}`}>{b}: {machine.counts[b] ?? 0}</li>
        ))}
      </ul>
      {machine.top_drivers.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold">Top drivers</h3>
          <ol className="space-y-1">
            {machine.top_drivers.slice(0, 5).map((d, i) => {
              const dev = byName.get(d.device_name);
              const expanded = open === i;
              return (
                <li key={`${d.device_name}-${d.factor}-${i}`} className="border border-slate-200 bg-white">
                  <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : i)}
                    className="flex w-full items-baseline gap-2 px-2 py-1 text-left hover:bg-slate-50">
                    <span aria-hidden>{expanded ? "▾" : "▸"}</span>
                    <span className="font-medium">{d.device_name}</span>
                    <span className="text-slate-600">{d.factor}</span>
                    <span className="ml-auto font-mono">+{d.points}</span>
                  </button>
                  {expanded && (
                    <div className="border-t border-slate-200 px-2 py-1 text-sm">
                      <p className="text-slate-700">{d.reason}</p>
                      {dev && (
                        <table className="mt-1 w-full">
                          <caption className="text-left text-xs text-slate-600">
                            {dev.device_name} ({dev.catalog_number}) scores {dev.score}
                          </caption>
                          <tbody>
                            {dev.factors.map((f) => (
                              <tr key={f.name} className="border-t border-slate-100">
                                <td className="pr-2">{f.name}</td>
                                <td className="pr-2 font-mono">+{f.points}</td>
                                <td className="text-slate-700">{f.reason}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}
      <p className="text-xs text-slate-500">Deterministic score, weights {machine.weights_version}.</p>
    </div>
  );
}
