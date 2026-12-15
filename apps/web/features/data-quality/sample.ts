/** Sample data health for the demo line (no API configured). Labelled "Sample data" wherever it is shown. */
import type { DataQuality, Finding } from "./types";

const iso = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString();

export function sampleDataQuality(lineId: string, lineName: string, hours = 24): DataQuality {
  const gap: Finding = {
    code: "gap", title: "Gap in the data", severity: "problem", address: "ns=2;s=Filler.GoodCount", machine_id: "m-filler",
    machine_name: "Filler", role: "good_count", role_label: "good count", since: iso(300), end: iso(288), ongoing: false, minutes: 12,
    detail: "no values for 12 min; the KPIs across it are shown with the gap, not filled in", during_production: true,
    fix: "connection", fix_link: "/settings/integrations/connections",
  };
  const reset: Finding = {
    code: "counter_reset", title: "Counter reset", severity: "note", address: "ns=2;s=Capper.GoodCount", machine_id: "m-capper",
    machine_name: "Capper", role: "good_count", role_label: "good count", since: iso(200), end: iso(200), ongoing: false, minutes: 0,
    detail: "went from 18240 to 0: a reset, not negative production", during_production: false, fix: null, fix_link: null,
  };
  const signal = (address: string, machine: string, role: string, label: string, status: "ok" | "note" | "problem", last: string, findings: Finding[]) => ({
    address, machine_id: `m-${machine.toLowerCase()}`, machine_name: machine, role, role_label: label, samples: 360,
    last_seen: iso(1), last_value: last, status, findings,
  });
  return {
    line_id: lineId, line_name: lineName, window_start: iso(hours * 60), window_end: iso(0), hours, monitored: true, truncated: false,
    kpis: {
      oee: { status: "check", label: "Check this", reasons: ["good count: gap in the data, no values for 12 min"], gaps: [{ start: gap.since, end: gap.end!, minutes: 12 }], minutes_affected: 12 },
      availability: { status: "trusted", label: "Trusted", reasons: [], gaps: [], minutes_affected: 0 },
      performance: { status: "check", label: "Check this", reasons: ["good count: gap in the data, no values for 12 min"], gaps: [{ start: gap.since, end: gap.end!, minutes: 12 }], minutes_affected: 12 },
      quality: { status: "trusted", label: "Trusted", reasons: [], gaps: [], minutes_affected: 0 },
    },
    machines: [],
    signals: [
      signal("ns=2;s=Filler.State", "Filler", "run_state", "machine state", "ok", "1", []),
      signal("ns=2;s=Filler.GoodCount", "Filler", "good_count", "good count", "problem", "41820", [gap]),
      signal("ns=2;s=Filler.RejectCount", "Filler", "reject_count", "reject count", "ok", "311", []),
      signal("ns=2;s=Capper.GoodCount", "Capper", "good_count", "good count", "note", "9120", [reset]),
    ],
    problems: [gap, reset],
    summary: "1 of 4 signals have a problem. KPIs that use them say check this.",
  };
}
