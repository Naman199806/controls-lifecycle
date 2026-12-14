/** Offline sample for the go-live checklist (no API configured). The sample plant starts empty and a "simulate next
 *  step" button walks it to all green, so the page can be tried without a plant. Everything it makes is labelled sample. */
import type { GoLiveFacts, PilotHealth, RehearsalReport } from "./checklist-types";

export const SAMPLE_PLANT = { id: "p-sample", name: "Lakeside Bottling (sample)" };

export function emptyFacts(): GoLiveFacts {
  return {
    plant_id: SAMPLE_PLANT.id, plant_name: SAMPLE_PLANT.name, line_id: null, shift_count: 0, lines_total: 0, lines_set_up: 0,
    class_a_total: 0, class_a_ready: 0, teams_total: 0, class_a_with_owner: 0, connections_mapped: 0, signals_mapped: 0,
    signals_live: 0, shifts_with_data: 0, first_downtime_minutes: null, tickets_routed: 0, tickets_accepted: 0,
    book_owner_set: false, book_bottleneck_set: false, book_has_fault_codes_or_docs: false, people_invited: 0, roles_in_use: 0,
    data_simulated: false,
  };
}

/** Everything done, on simulated data unless overridden. */
export function liveFacts(over: Partial<GoLiveFacts> = {}): GoLiveFacts {
  return {
    ...emptyFacts(), line_id: "l-sample", shift_count: 3, lines_total: 1, lines_set_up: 1, class_a_total: 4, class_a_ready: 4,
    teams_total: 3, class_a_with_owner: 4, connections_mapped: 1, signals_mapped: 12, signals_live: 12, shifts_with_data: 1,
    first_downtime_minutes: 74, tickets_routed: 2, tickets_accepted: 1, book_owner_set: true, book_bottleneck_set: true,
    book_has_fault_codes_or_docs: true, people_invited: 4, roles_in_use: 3, data_simulated: true, ...over,
  };
}

/** The sample plant after n of its 10 steps (the order the checklist suggests). */
export function factsAtStep(n: number): GoLiveFacts {
  const full = liveFacts();
  const f = emptyFacts();
  const steps: Array<Partial<GoLiveFacts>> = [
    { shift_count: full.shift_count },
    { line_id: full.line_id, lines_total: 1, lines_set_up: 1 },
    { class_a_total: full.class_a_total, class_a_ready: full.class_a_ready },
    { teams_total: full.teams_total, class_a_with_owner: full.class_a_with_owner },
    { connections_mapped: 1, signals_mapped: full.signals_mapped, signals_live: full.signals_live, data_simulated: true },
    { shifts_with_data: 1 },
    { first_downtime_minutes: full.first_downtime_minutes },
    { tickets_routed: full.tickets_routed, tickets_accepted: full.tickets_accepted },
    { book_owner_set: true, book_bottleneck_set: true, book_has_fault_codes_or_docs: true },
    { people_invited: full.people_invited, roles_in_use: full.roles_in_use },
  ];
  return Object.assign(f, ...steps.slice(0, Math.max(0, Math.min(10, n))));
}

export const SAMPLE_STEPS = 10;

/** Sample readiness report of one simulated shift against the sample plant's own stations and tags. */
export function sampleRehearsal(plantId = SAMPLE_PLANT.id): RehearsalReport {
  const stations = [
    { name: "Depalletiser", tags: 3, ok: true, detail: "3 of 3 mapped tags sent values" },
    { name: "Filler", tags: 5, ok: true, detail: "5 of 5 mapped tags sent values" },
    { name: "Capper", tags: 3, ok: true, detail: "3 of 3 mapped tags sent values" },
    { name: "Labeller", tags: 3, ok: false, detail: "Tag Labeller.Speed was not mapped: its stops have no speed to compare with" },
  ];
  const checks = [
    { name: "Every mapped tag sent a value", ok: true, detail: "11 of 11 mapped tags" },
    { name: "Stops found match the simulator's own record", ok: true, detail: "9 stops found, 9 simulated" },
    { name: "Downtime minutes match", ok: true, detail: "74 min found, 74 min simulated" },
    { name: "Every station has run state and a good count", ok: false, detail: "Labeller has no speed tag" },
  ];
  return {
    label: "SIMULATED TEST: a simulated shift on this plant's own stations and tags, not validation on a real plant",
    simulated: true, generated_at: "2027-01-04T06:00:00+00:00", plant_id: plantId, stations, checks,
    passed: checks.filter((c) => c.ok).length, total: checks.length,
    shift: { hours: 8, stops: 9, downtime_minutes: 74, good_count: 46210 },
  };
}

export function samplePilotHealth(): PilotHealth {
  return {
    generated_at: "2027-01-12T09:00:00+00:00",
    pilots: [
      { plan_id: "pl-1", tenant: "Lakeside Foods", plant: "Lakeside Bottling", line: "Line 2", days_since_data: 0, open_tickets: 4,
        people_active_week: 9, oee_pct: 61.5, downtime_minutes_week: 412, shifts_with_data: 9, quiet: false, quiet_reason: null, simulated: false },
      { plan_id: "pl-2", tenant: "Harbor Packaging", plant: "Harbor Plant 1", line: "Case packer", days_since_data: 4, open_tickets: 7,
        people_active_week: 2, oee_pct: 48.0, downtime_minutes_week: 655, shifts_with_data: 14, quiet: true, quiet_reason: "No data for 4 days", simulated: false },
      { plan_id: "pl-3", tenant: "Demo Co (rehearsal)", plant: "Rehearsal plant", line: "Line A", days_since_data: 0, open_tickets: 1,
        people_active_week: 3, oee_pct: null, downtime_minutes_week: 74, shifts_with_data: 1, quiet: false, quiet_reason: null, simulated: true },
    ],
  };
}
