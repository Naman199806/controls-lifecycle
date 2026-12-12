/** One plain-language entry per KPI or term the app shows (brief 174). `plain` is the one-sentence meaning, `how` is
 *  the calculation in words, `source` names the deterministic rule behind the number. Display only: nothing here
 *  computes a verdict, and no model writes these. Keep `GLOSSARY_KEYS` and the `<Explain term=...>` calls in step
 *  (lib/glossary.test.ts checks both ways). */
export interface GlossaryEntry { term: string; plain: string; how: string; source: string }

export const GLOSSARY = {
  oee: { term: "OEE", plain: "The share of the time a line was meant to run that it made good parts at full speed.",
    how: "Availability × performance × quality.", source: "rules.kpi" },
  availability: { term: "Availability", plain: "How much of the planned running time the line was actually running.",
    how: "(Planned production time − unplanned stop minutes) ÷ planned production time. Planned stops are not counted.", source: "rules.kpi" },
  performance: { term: "Performance", plain: "How fast the line ran compared with its ideal speed while it was running.",
    how: "Ideal output time for the parts made ÷ run time.", source: "rules.kpi" },
  quality: { term: "Quality", plain: "The share of parts made that were good the first time.",
    how: "Good parts ÷ (good parts + scrap).", source: "rules.kpi" },
  mttr: { term: "MTTR", plain: "How long a typical stop takes to fix: minutes from stopping to running again.",
    how: "Total minutes stopped by failures ÷ number of failures. Lower is better.", source: "rules.kpi, rules.impact" },
  mtbf: { term: "MTBF", plain: "How long a machine usually runs between failures.",
    how: "Run minutes ÷ number of failures. Higher is better. With no failures there is no figure.", source: "rules.kpi" },
  recovered: { term: "Downtime minutes recovered", plain: "Minutes a month the line stays running that it would not have under the baseline.",
    how: "Minutes saved from faster fixes plus minutes saved from fewer stops, scaled to a month, pilot window against baseline window.", source: "rules.impact" },
  repeat_stop: { term: "Repeat stops", plain: "Stops that hit the same fault on the same machine again within 14 days.",
    how: "Count of stops whose machine and fault already stopped in the 14 days before.", source: "rules.impact" },
  planned_stop: { term: "Planned stop", plain: "Time the line was meant to be stopped: changeover, cleaning, breaks, planned maintenance.",
    how: "Taken out of the planned running time, so it never counts as a loss.", source: "rules.kpi" },
  baseline: { term: "Baseline", plain: "The earlier period you compare against, from before the change.",
    how: "Stops and counts from the baseline window, measured the same way as the pilot window.", source: "rules.impact" },
  pilot_window: { term: "Pilot window", plain: "The period after the change that is measured against the baseline.",
    how: "Stops and counts from the pilot dates, measured the same way as the baseline.", source: "rules.impact" },
  coverage_warning: { term: "Coverage warning", plain: "A note that some data is missing, so the number may be off.",
    how: "Raised when days have no production counts or stops have no end time. Those rows are left out, never guessed.", source: "rules.kpi" },
  near_miss: { term: "Near miss", plain: "Something that could have caused harm or a stop but did not.",
    how: "Logged by a person; counted as entered, not inferred.", source: "rules.kpi" },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;
export const GLOSSARY_KEYS = Object.keys(GLOSSARY) as GlossaryKey[];

/** One line of "what to do" when a number is worse than its own baseline. Only the data already on screen is used,
 *  never a target we made up. Returns null when the number is not worse or there is nothing to compare. */
export function whatToDo(term: "oee" | "availability" | "mttr" | "repeat_stop", now: number | null | undefined,
  before: number | null | undefined, topLoss?: string | null): string | null {
  if (now == null || before == null) return null;
  const lowerIsBetter = term === "mttr" || term === "repeat_stop";
  const worse = lowerIsBetter ? now > before : now < before;
  if (!worse) return null;
  const where = topLoss ? ` Start with the biggest loss: ${topLoss}.` : "";
  switch (term) {
    case "mttr": return `Fixes are taking longer than the baseline.${where || " Open the slowest recent stop and see which step took the time."}`;
    case "repeat_stop": return `The same faults are coming back.${where || " Open the repeat stops and check the first fix."}`;
    case "availability": return `The line is stopping more than the baseline.${where}`;
    default: return `Lower than the baseline.${where || " Check availability, performance and quality to see which one fell."}`;
  }
}
