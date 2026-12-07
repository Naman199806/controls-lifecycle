import type { Match } from "@/lib/types";

export function SparesCell({ m }: { m?: Match }) {
  if (!m) return <span className="text-slate-400">—</span>;
  if (m.match_type === "exact") return <span className="bg-green-100 px-1.5 text-green-900">{m.qty_available} in stock{m.bins.length ? `, ${m.bins.join(", ")}` : ""}</span>;
  if (m.match_type === "series_mismatch") return <span className="bg-amber-100 px-1.5 text-amber-900">Series mismatch: has /{m.mismatch_series.join(", /")}, not a valid spare</span>;
  return <span className="bg-red-100 px-1.5 font-semibold text-red-900">No spare</span>;
}
