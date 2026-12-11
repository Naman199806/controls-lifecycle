/** Offline (no API configured) migration center: an in-memory demo built on the generated reports in
 *  ./center-demo-data (real parser output on synthetic files). Sample data, not plant records. */
import {
  DEMO_ASSET_DRY_RUN, DEMO_ASSET_MAPPING, DEMO_DOWNTIME_DRY_RUN, DEMO_DOWNTIME_MAPPING, DEMO_RECONCILE_AFTER,
  DEMO_RECONCILE_BEFORE, DEMO_SOURCES,
} from "./center-demo-data";
import type {
  DryRunReport, DryRunStep, ImportStep, MappingResult, MappingTemplate, MigrationProgress, MigrationProject,
  MigrationStep, OpenIssue, Phase, ResyncResult, Scope,
} from "./center-types";

export const PHASES: Phase[] = ["discover", "line_pilot", "parallel_run", "expand", "cutover"];
const PHASE_LABEL: Record<Phase, string> = {
  discover: "Discover", line_pilot: "Line pilot", parallel_run: "Parallel run", expand: "Expand lines",
  cutover: "Cut-over (optional)",
};
const T0 = Date.parse("2026-12-01T08:00:00Z");
const at = (minutes: number) => new Date(T0 + minutes * 60_000).toISOString();

interface State { projects: MigrationProject[]; steps: Record<string, MigrationStep[]>; templates: MappingTemplate[]; seq: number }
let state: State | null = null;

function label(source: string): string {
  return DEMO_SOURCES.find((s) => s.key === source)?.label ?? source;
}

function counts(r: DryRunReport, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return { total_rows: r.total_rows, valid_rows: r.valid_rows, rejected: r.rejected.length,
    duplicates: r.duplicates.length, unmatched: r.unmatched.length, will_create: r.will_create,
    will_update: r.will_update, ...extra };
}

function step(s: State, projectId: string, kind: MigrationStep["kind"], entity: string | null,
  status: MigrationStep["status"], c: Record<string, unknown>, report: Record<string, unknown>,
  filename: string | null = null): MigrationStep {
  s.seq += 1;
  const st: MigrationStep = { id: `step-${s.seq}`, kind, entity, status, filename, counts: c, report,
    created_at: at(s.seq * 7) };
  (s.steps[projectId] ??= []).unshift(st);
  return st;
}

function seed(): State {
  const s: State = { projects: [], steps: {}, templates: [], seq: 0 };
  const project = (id: string, name: string, source: string, phase: Phase): MigrationProject => ({
    id, name, source, source_label: label(source), scope: "line", plant_id: "plant-akron", line_id: "line-a1",
    phase, cutover: {}, created_at: at(0), updated_at: at(60),
  });
  const cmms = project("mig-maximo", "Maximo, Filler line 1 first", "maximo", "parallel_run");
  const mes = project("mig-ignition", "Ignition MES, Filler line 1", "ignition", "line_pilot");
  s.projects.push(mes, cmms);
  step(s, cmms.id, "map", "assets", "done", { fields: Object.keys(DEMO_ASSET_MAPPING.column_map).length },
    { column_map: DEMO_ASSET_MAPPING.column_map, template_version: 1 });
  step(s, cmms.id, "dry_run", "assets", "warning", counts(DEMO_ASSET_DRY_RUN), { ...DEMO_ASSET_DRY_RUN }, "maximo_assets.csv");
  step(s, cmms.id, "phase", null, "done", {}, { from: "discover", to: "line_pilot" });
  step(s, cmms.id, "import", "assets", "warning",
    counts(DEMO_ASSET_DRY_RUN, { created: DEMO_ASSET_DRY_RUN.will_create, updated: DEMO_ASSET_DRY_RUN.will_update }),
    { ...DEMO_ASSET_DRY_RUN, written: true }, "maximo_assets.csv");
  step(s, cmms.id, "phase", null, "done", {}, { from: "line_pilot", to: "parallel_run" });
  step(s, cmms.id, "resync", "assets", "warning",
    counts(DEMO_ASSET_DRY_RUN, { created: 0, updated: DEMO_ASSET_DRY_RUN.valid_rows, missing: 0, only_in_ours: 0 }),
    { before: DEMO_RECONCILE_AFTER, after: DEMO_RECONCILE_AFTER }, "maximo_assets_monday.csv");
  step(s, mes.id, "dry_run", "downtime", "warning", counts(DEMO_DOWNTIME_DRY_RUN), { ...DEMO_DOWNTIME_DRY_RUN },
    "ignition_downtime.csv");
  step(s, mes.id, "phase", null, "done", {}, { from: "discover", to: "line_pilot" });
  s.templates.push({ id: "tpl-1", source: "maximo", entity: "assets", column_map: DEMO_ASSET_MAPPING.column_map,
    version: 1, updated_at: at(5) });
  return s;
}

const SAVED = "racklore.mock.migrations";
/** Projects started in this tab survive a page reload (sample data only). */
function loadSaved(): MigrationProject[] {
  try { return typeof window === "undefined" ? [] : JSON.parse(window.sessionStorage.getItem(SAVED) ?? "[]"); } catch { return []; }
}
function save(p: MigrationProject): void {
  try { if (typeof window !== "undefined") window.sessionStorage.setItem(SAVED, JSON.stringify([p, ...loadSaved()].slice(0, 20))); } catch { /* storage off */ }
}

function db(): State {
  if (!state) {
    state = seed();
    const saved = loadSaved();
    state.projects.unshift(...saved);
    state.seq += saved.length;
  }
  return state;
}

/** Test hook: start from the seed again. */
export function resetMock(): void {
  state = null;
}

function find(id: string): MigrationProject {
  const p = db().projects.find((x) => x.id === id);
  if (!p) throw new Error(`Migration project ${id} not found in sample data`);
  return p;
}

const isMes = (source: string) => DEMO_SOURCES.find((s) => s.key === source)?.group === "mes";

export function mockListProjects(): MigrationProject[] {
  return [...db().projects];
}

export function mockCreateProject(body: { name: string; source: string; scope: Scope; plant_id: string;
  line_id?: string | null }): MigrationProject {
  const s = db();
  s.seq += 1;
  const p: MigrationProject = { id: `mig-new-${s.seq}-${Date.now().toString(36)}`, name: body.name, source: body.source,
    source_label: label(body.source), scope: body.scope, plant_id: body.plant_id, line_id: body.line_id ?? null,
    phase: "discover", cutover: {}, created_at: at(s.seq * 7), updated_at: at(s.seq * 7) };
  s.projects.unshift(p);
  save(p);
  return p;
}

export function mockProgress(id: string): MigrationProgress {
  const p = find(id);
  const steps = db().steps[id] ?? [];
  const i = PHASES.indexOf(p.phase);
  const live = steps.filter((x) => x.status !== "failed");
  const steps_done: Record<string, number> = {};
  for (const x of live) if (x.kind !== "phase" && x.kind !== "cutover") steps_done[x.kind] = (steps_done[x.kind] ?? 0) + 1;
  const countsBy: Record<string, Record<string, unknown>> = {};
  const issues: OpenIssue[] = [];
  const seen = new Set<string>();
  for (const x of steps) {
    if (!x.entity) continue;
    if ((x.kind === "import" || x.kind === "resync") && x.status !== "failed" && !countsBy[x.entity]) countsBy[x.entity] = x.counts;
    if ((x.kind === "dry_run" || x.kind === "import" || x.kind === "resync") && !seen.has(x.entity)) {
      seen.add(x.entity);
      for (const [kind, key] of [["rejected_rows", "rejected"], ["duplicates", "duplicates"],
        ["unmatched_machines", "unmatched"], ["missing_in_racklore", "missing"]] as const) {
        const n = x.counts[key];
        if (typeof n === "number" && n > 0) issues.push({ entity: x.entity, kind, count: n, step_id: x.id, step_kind: x.kind });
      }
    }
  }
  const latest = new Map<string, MigrationStep>();
  for (const x of steps) if (!latest.has(x.kind)) latest.set(x.kind, x);
  return {
    project: p,
    phases: PHASES.map((key, j) => ({ key, label: PHASE_LABEL[key],
      state: j < i ? "done" : j === i ? "current" : j === i + 1 ? "next" : "later" })),
    steps_done, counts: countsBy, open_issues: issues, latest_steps: [...latest.values()],
    resync_how: "Schedule the same export into the collector's watched folder (or repeat it); upload it here to reconcile.",
  };
}

export function mockSteps(id: string): MigrationStep[] {
  find(id);
  return [...(db().steps[id] ?? [])];
}

export function mockDetect(id: string, entity: string | null): MappingResult {
  const p = find(id);
  const base = (entity ?? (isMes(p.source) ? "downtime" : "assets")) === "downtime" ? DEMO_DOWNTIME_MAPPING : DEMO_ASSET_MAPPING;
  const tpl = db().templates.find((t) => t.source === p.source && t.entity === base.entity);
  const src = DEMO_SOURCES.find((s) => s.key === p.source);
  return { ...base, source: p.source, entities: src?.entities.filter((e) => !["devices", "documents"].includes(e)) ?? [base.entity],
    template_version: tpl?.version ?? null, importable: true };
}

function report(id: string, entity: string | null): DryRunReport {
  const p = find(id);
  return (entity ?? (isMes(p.source) ? "downtime" : "assets")) === "downtime" ? DEMO_DOWNTIME_DRY_RUN : DEMO_ASSET_DRY_RUN;
}

export function mockDryRun(id: string, entity: string | null, filename: string): DryRunStep {
  const r = report(id, entity);
  const st = step(db(), id, "dry_run", r.entity, r.rejected.length || r.unmatched.length || r.duplicates.length ? "warning" : "done",
    counts(r), { ...r }, filename);
  return { step: st, report: r };
}

export function mockImport(id: string, entity: string | null, filename: string): ImportStep {
  const r = { ...report(id, entity), written: true };
  const st = step(db(), id, "import", r.entity, "warning",
    counts(r, { created: r.will_create, updated: r.will_update }), { ...r }, filename);
  return { step: st, report: r, import_id: `imp-${st.id}`, import_kind: r.entity === "assets" ? "assets" : "kpis",
    review_hint: "Rows that need a person wait in the review queue; nothing was guessed" };
}

export function mockResync(id: string, entity: string | null, filename: string): ResyncResult {
  const r = report(id, entity);
  const st = step(db(), id, "resync", r.entity, "done",
    counts(r, { created: DEMO_RECONCILE_BEFORE.missing.length, updated: DEMO_RECONCILE_BEFORE.matched, missing: 0 }),
    { before: DEMO_RECONCILE_BEFORE, after: DEMO_RECONCILE_AFTER }, filename);
  return { step: st, before: DEMO_RECONCILE_BEFORE, after: DEMO_RECONCILE_AFTER, import_id: `imp-${st.id}` };
}

export function mockSetPhase(id: string, phase: Phase): MigrationProject {
  const p = find(id);
  const i = PHASES.indexOf(p.phase);
  const j = PHASES.indexOf(phase);
  if (j > i + 1) throw new Error(`Go through ${PHASE_LABEL[PHASES[i + 1]]} first`);
  if (j > i && phase === "parallel_run" && !(db().steps[id] ?? []).some((x) => x.kind === "import" || x.kind === "resync"))
    throw new Error("Import data before the parallel run");
  step(db(), id, "phase", null, "done", {}, { from: p.phase, to: phase });
  p.phase = phase;
  return p;
}

export function mockCutover(id: string, body: { move_first: string[]; stays_in_source: string[]; notes: string;
  sign_off: boolean }): MigrationProject {
  const p = find(id);
  p.cutover = { move_first: body.move_first, stays_in_source: body.stays_in_source, notes: body.notes,
    ...(body.sign_off ? { signed_off_by: "you", signed_off_at: new Date().toISOString() } : {}) };
  step(db(), id, "cutover", null, "done", {}, p.cutover);
  return p;
}

export function mockSaveTemplate(source: string, entity: string, column_map: Record<string, string>,
  projectId?: string): MappingTemplate {
  const s = db();
  const cur = s.templates.find((t) => t.source === source && t.entity === entity);
  const t: MappingTemplate = { id: cur?.id ?? `tpl-${s.seq + 1}`, source, entity, column_map,
    version: (cur?.version ?? 0) + 1, updated_at: new Date().toISOString() };
  s.templates = [...s.templates.filter((x) => x !== cur), t];
  if (projectId) step(s, projectId, "map", entity, "done", { fields: Object.keys(column_map).length },
    { column_map, template_version: t.version });
  return t;
}
