/** Offline sample for the plant PC lines: fictional PCs. Used only with no API configured. */
import type { PlantPc, PlantPcList } from "./types";

const at = (s: number) => new Date(Date.now() - s * 1000).toISOString();

export const sample = (): PlantPcList => ({
  tenant_id: "t-a",
  items: [
    { site: "Line 1", state: "problem", reported_at: at(20), problems: [
      { kind: "disk", code: "disk_filling", urgent: false, since: at(7200), values: { free_gb: 10.2, days: 5.1 }, message: "Disk full in about 5 days at this rate (10.2 GB free)." },
      { kind: "restarts", code: "restarts", urgent: false, since: at(86400), values: { count: 4, near: "2:00", power: 4, crash: 0 }, message: "Restarted 4 times this week, always near 2:00." },
    ] },
    { site: "Line 2", state: "ok", reported_at: at(25), problems: [] },
    { site: "Line 4", state: "not_reported", reported_at: null, problems: [] },
  ],
});

export const samplePc = (site: string): PlantPc | null => sample().items.find((i) => i.site === site) ?? null;
