/** Demo data (no API configured): synthetic department requests and stops, labelled sample. Nothing real. */
import type { StopPart } from "./logic";

const HOUR = 3_600_000;
export const SAMPLE_PERSON = { id: "sample-pat", name: "Pat Okafor (sample)" };

/** `hoursAgo` backdates a sample so the queue shows ages and one SLA breached twice. */
export const SAMPLE_REQUESTS: { kind: string; hoursAgo: number; form: Record<string, string> }[] = [
  { kind: "eng_change", hoursAgo: 20, form: { what: "Add a guide rail at the capper infeed", why: "Bottles tip over at speed", affected: "Capper, SOP-014" } },
  { kind: "ci_idea", hoursAgo: 30, form: { category: "speed", idea: "Stage spare label rolls beside the labeller" } },
  { kind: "npi_issue", hoursAgo: 120, form: { product: "Sample 750 ml launch", issue: "Label skew at the new bottle height" } },
];

export function sampleStops(now = Date.now()): StopPart[] {
  const stop = (n: number, hoursAgo: number, machine: string, reason: string, minutes: number): StopPart => ({
    stop_id: `sample-stop-${n}`, segment: 0, started_at: new Date(now - hoursAgo * HOUR).toISOString(), line_name: "Sample line",
    machine_name: machine, reason, minutes, department_key: null,
  });
  return [stop(1, 3, "Capper", "Cap torque out of spec", 18), stop(2, 9, "Filler", "HMI lost the PLC connection", 11), stop(3, 26, "Labeller", "Wrong work instruction for the format", 24)];
}
