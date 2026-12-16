/** What each KPI is: name, unit, direction, formula and source. The 224 library (catalog.json, checked against the
 *  server's) plus the few figures the existing rules report that the library has no key for. */
import catalog from "../kpi-library/catalog.json" with { type: "json" };

export interface MetricDefinition {
  name: string; unit: string; direction: "up" | "down"; formula: string; source: string;
}

const EXTRA: Record<string, MetricDefinition> = {
  downtime_minutes: { name: "Downtime", unit: "min", direction: "down", formula: "Unplanned stop minutes; overlapping stops count once", source: "rules.kpi" },
  recovered_minutes: { name: "Recovered by verified fixes", unit: "min", direction: "up", formula: "Stop minutes before the fix minus after it", source: "rules.weekly_review" },
  mtbf_minutes: { name: "MTBF", unit: "min", direction: "up", formula: "Operating time / failures", source: "SMRP Best Practices: Mean Time Between Failures" },
  repeat_stops: { name: "Repeat stops", unit: "stops", direction: "down", formula: "Stops with a fault already seen on that machine", source: "rules.focus" },
  stops: { name: "Stops", unit: "stops", direction: "down", formula: "Unplanned stops counted", source: "rules.focus" },
  reason_coverage: { name: "Stop minutes with a reason", unit: "%", direction: "up", formula: "Stop minutes with a reason / stop minutes", source: "rules.stop_reasons" },
  running_time: { name: "Running", unit: "%", direction: "up", formula: "Running time / time seen today", source: "Live connection" },
};

const LIBRARY = catalog.kpis as unknown as { key: string; name: string; unit: string; direction: "up" | "down"; formula_text: string; source: string }[];
const BY_KEY = new Map<string, MetricDefinition>(LIBRARY.map((k) => [k.key, { name: k.name, unit: k.unit, direction: k.direction, formula: k.formula_text, source: k.source }]));

/** Names the existing rules use for a library KPI. */
const ALIAS: Record<string, string> = { quality: "quality_rate", mttr_minutes: "mttr" };

export function definitionOf(kpi: string): MetricDefinition {
  const key = ALIAS[kpi] ?? kpi;
  return BY_KEY.get(key) ?? EXTRA[key] ?? {
    name: key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()), unit: "", direction: "up", formula: "Custom KPI of your company", source: "KPI library",
  };
}
