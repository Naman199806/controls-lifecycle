/** Simulated alarm views for mock mode (no API configured). Synthetic text and numbers only. */
import type { LineAlarms } from "./alarm-types";

const HOUR = 3_600_000;

export function simulateAlarms(asOf: number, machineNames: string[]): LineAlarms {
  const [m1 = "Filler", m2 = m1] = machineNames;
  const iso = (msAgo: number) => new Date(asOf - msAgo).toISOString();
  return {
    as_of: iso(0),
    source_label: "Simulated alarm journal",
    kpis: {
      window_hours: 24,
      activations: 188,
      rate_per_hour: 7.8,
      rate_per_10min: 1.3,
      rate_band: "manageable",
      peak_10min: 14,
      flood_count: 1,
      flood_minutes: 18,
      standing: [{ key: "A-203", text: "Low glue level", hours: 31 }],
      chattering: [{ key: "A-118", text: "Case sensor flicker", count: 22, share: 22 / 188 }],
      top: [
        { key: "A-118", text: "Case sensor flicker", count: 41, share: 41 / 188 },
        { key: "A-077", text: "Bottle jam at infeed", count: 33, share: 33 / 188 },
        { key: "A-203", text: "Low glue level", count: 18, share: 18 / 188 },
      ],
    },
    suggestions: [
      { stop_id: "sim-stop-1", machine_name: m1, stop_started_at: iso(2 * HOUR), alarm_text: "Bottle jam at infeed",
        alarm_raised_at: iso(2 * HOUR + 40_000), suggested_reason: "Product jam", state: "pending" },
      { stop_id: "sim-stop-2", machine_name: m2, stop_started_at: iso(5 * HOUR), alarm_text: "Servo drive overload",
        alarm_raised_at: iso(5 * HOUR + 12_000), suggested_reason: null, state: "pending" },
    ],
  };
}
