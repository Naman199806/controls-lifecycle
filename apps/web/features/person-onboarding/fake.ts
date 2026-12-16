/**
 * The labelled SAMPLE welcome flow (offline, no API). `?as=<department>` picks who you are, `?data=none` is a plant with
 * no data yet and `?goals=none` means your manager proposed nothing; both choices stick for the tab. Progress is kept in
 * this browser, so leaving and coming back resumes. Nothing here is from a real plant.
 */
import { currentStep, flow, stepsFor } from "./logic";
import type { Action, DepartmentKey, KpiNumber, Overview, PatchItem, StepKey, Template } from "./types";

interface Persona {
  name: string; title: string; department: string; patch: [PatchItem["kind"], string][];
  action: Pick<Action, "title" | "body" | "cta" | "href" | "confirm" | "detail">;
  kpis: [string, string, string, number | null][];
  template?: [string, string, [string, string[]][]];
}

const P = (name: string, title: string, department: string, patch: Persona["patch"], action: Persona["action"],
  kpis: Persona["kpis"], template?: Persona["template"]): Persona => ({ name, title, department, patch, action, kpis, template });
const A = (title: string, body: string, cta: string, href: string, confirm: string | null = null, detail = ""): Persona["action"] =>
  ({ title, body, cta, href, confirm, detail });

export const PERSONAS: Record<DepartmentKey, Persona> = {
  plant_leadership: P("Sam Reyes", "Plant manager, Akron", "Plant leadership", [["department", "Plant leadership"]],
    A("Review one department's goals", "Open one department, look at its goals and what is slipping.", "Open departments",
      "/departments", "I reviewed this department's goals"),
    [["cost_of_downtime", "Cost of downtime", "cost", null], ["goals_on_track", "Goals on track", "%", 67]]),
  production: P("Taylor Moss", "Line lead, Filler line 1", "Production", [["line", "Filler line 1"]],
    A("Tag reasons on today's untagged stops", "Give each of today's stops a reason, two taps each.", "Tag stops", "/floor/stops",
      null, "3 untagged stops today on your lines."),
    [["oee", "OEE", "%", 62], ["availability", "Availability", "%", 81], ["schedule_attainment", "Schedule attainment", "%", null]],
    ["shift_handover", "Shift handover", [["Line", ["Stops still open and their reasons", "Product on hold"]]]]),
  maintenance: P("Devon Price", "Maintenance technician", "Maintenance and reliability", [["machine", "Filler"]],
    A("Close a work order from the phone", "Pick an open work order, note what fixed it and close it.", "Open work orders", "/floor?v=work"),
    [["mttr", "MTTR", "h", 1.4], ["pm_compliance", "PM compliance", "%", null]],
    ["pm_by_usage", "PM by usage", [["Set up", ["Machine", "Usage counter", "Interval"]]]]),
  quality: P("Skyler Ng", "Quality engineer", "Quality", [["process", "Incoming quality, Akron"]],
    A("Log or release a hold", "Put suspect product on hold, or release one that is cleared.", "Open holds", "/tickets/new?kind=quality_hold"),
    [["first_pass_yield", "First pass yield", "%", 97.2], ["scrap_rate", "Scrap", "%", null]],
    ["hold_and_rework", "Hold and rework flow", [["Hold", ["What, how much and where", "Why"]]]]),
  controls: P("Emerson Hale", "Controls engineer", "Controls and automation", [["area", "Controls, Akron"]],
    A("Open data health and fix one gap", "Find a signal that cannot be trusted and fix its cause in the source.", "Open data health",
      "/lines/line-a1/data-health", "I fixed this gap"),
    [["data_trust", "Data trust", "%", 88], ["alarms_per_operator_hour", "Alarms per operator hour", "", null]],
    ["connection_checklist", "Connection checklist", [["Check", ["Signals map to the right machine", "Clock is in step"]]]]),
  process_engineering: P("Rowan Ives", "Process engineer", "Process engineering", [["process", "Filling"]],
    A("Review an SOP or open an engineering change", "Review one SOP, or open an engineering change for something that should change.",
      "Open process work", "/departments/process_engineering/work"),
    [["cpk", "Cpk", "", null], ["cycle_time_vs_standard", "Cycle time vs standard", "%", 104]],
    ["engineering_change", "Engineering change", [["Approve", ["Quality approves", "Production approves"]]]]),
  continuous_improvement: P("Sage Whit", "CI engineer", "Continuous improvement", [["area", "Packaging hall"]],
    A("Turn one idea into a project", "Pick an idea from the queue and make it a project; its author stays credited.", "Open ideas",
      "/departments/continuous_improvement/work"),
    [["verified_minutes", "Verified minutes recovered", "min", 340], ["verified_savings", "Verified savings", "cost", null]],
    ["a3_kaizen", "A3 and kaizen", [["A3", ["Background", "Current state", "Target"]]]]),
  npi: P("Ellis Ward", "NPI engineer", "NPI / launch", [["launch", "Cap launch"]],
    A("Start a launch from the APQP / PPAP template", "Name the product: the gate review and the 18 PPAP items are made for you.",
      "Start a launch", "/departments/npi/work"),
    [["gates_on_time", "Gates on time", "%", null], ["ppap_status", "PPAP status", "open items", 4]],
    ["launch_apqp_ppap", "Launch: APQP phases and PPAP", [["APQP phases", ["Plan and define the program"]], ["PPAP elements", ["Design records", "Control plan", "Part submission warrant (PSW)"]]]]),
};

export const isDepartmentKey = (v: string | null): v is DepartmentKey => !!v && v in PERSONAS;

export interface SampleState {
  confirmed: boolean; numbersSeen: boolean; step3: boolean; skipped: StepKey[]; requests: number; answered: string[];
}
export const freshState = (): SampleState => ({ confirmed: false, numbersSeen: false, step3: false, skipped: [], requests: 0, answered: [] });
export interface Choice { as: DepartmentKey; noData: boolean; noGoals: boolean }

export function sampleOverview({ as, noData, noGoals }: Choice, st: SampleState): Overview {
  const p = PERSONAS[as];
  const all = noGoals ? [] : [{ id: "goal-sample-1", title: `${p.department}: move ${p.kpis[0][1]}`, unit: p.kpis[0][2], baseline: 60, target: 70, due: "2027-03-31" }];
  const goals = all.filter((g) => !st.answered.includes(g.id));
  const steps = stepsFor(as, goals.length, st.answered.length > 0);
  const done = ["sign_in", ...(st.confirmed ? ["patch"] : []), ...(st.step3 ? ["action"] : []), ...(st.numbersSeen ? ["numbers"] : []),
    ...(st.answered.length && !goals.length ? ["goals"] : [])];
  const marked = flow(steps, done, st.skipped);
  const sample = noData && as !== "npi" && !st.step3;
  const numbers: KpiNumber[] = p.kpis.map(([key, name, unit, value]) => ({
    key, name, unit, value: noData ? null : value, status: noData || value === null ? "no_data" : "live",
    feed_hint: "Fed by Line data: production counts and the stop log of the line.", feed_href: "/add-data",
  }));
  const templates: Template[] = p.template ? [{ key: p.template[0], department_key: as, title: p.template[1],
    sections: p.template[2].map(([title, items]) => ({ title, items })) }] : [];
  return {
    in_chart: true, name: p.name, title: p.title, department_key: as, department: p.department, plant_id: "plant-akron",
    invite_reason: `Maria added you as ${p.patch[0][0] === "line" ? `line owner of ${p.patch[0][1]}` : `${p.title} in ${p.department}`}`,
    steps: marked, current: currentStep(marked),
    patch: p.patch.map(([kind, label]) => ({ kind, label, target_id: label })), open_requests: st.requests,
    action: {
      department_key: as, ...p.action, sample, done: st.step3,
      ...(sample ? { cta: "Open the sample line", href: "/try", confirm: "I tried it on the sample line",
        detail: "Sample line. This is not your plant's data: nothing of yours is loaded yet." } : {}),
    },
    numbers, goals, templates, champion: [],
  };
}
