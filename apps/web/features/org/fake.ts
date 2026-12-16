/**
 * A labelled SAMPLE company (brief 223): 2 plants, the 8 departments, about 40 people and a few dotted lines. The same
 * people as store.org_fake.FakeOrg. Not from any real plant. Used by the offline demo and by other briefs' screens.
 */
import type { Department, Level, LinkRef, OrgView, PositionView, Targets } from "./types";

export const DEPARTMENTS: [string, string][] = [
  ["plant_leadership", "Plant leadership"], ["production", "Production"], ["maintenance", "Maintenance and reliability"],
  ["quality", "Quality"], ["controls", "Controls and automation"], ["process_engineering", "Process engineering"],
  ["continuous_improvement", "Continuous improvement"], ["npi", "NPI / launch"],
];

// email, name (null = vacant), title, department, plant, level, manager's email
type Seed = [string, string | null, string, string, "a" | "d" | null, Level, string | null];
const boss = (s: string) => `${s}@sample.example`;
const PEOPLE: Seed[] = [
  ["dana.ortiz@sample.example", "Dana Ortiz", "VP operations", "plant_leadership", null, "director", null],
  ["sam.reyes@sample.example", "Sam Reyes", "Plant manager, Akron", "plant_leadership", "a", "director", boss("dana.ortiz")],
  ["lee.park@sample.example", "Lee Park", "Plant manager, Dayton", "plant_leadership", "d", "director", boss("dana.ortiz")],
  ["ci.lead@sample.example", "Noor Haddad", "Continuous improvement manager", "continuous_improvement", null, "manager", boss("dana.ortiz")],
  ["npi.lead@sample.example", "Priya Nair", "Launch manager", "npi", null, "manager", boss("dana.ortiz")],
  ["prod.akron@sample.example", "Chris Boyd", "Production manager", "production", "a", "manager", boss("sam.reyes")],
  ["maint.akron@sample.example", "Morgan Diaz", "Maintenance manager", "maintenance", "a", "manager", boss("sam.reyes")],
  ["qual.akron@sample.example", "Avery Kim", "Quality manager", "quality", "a", "manager", boss("sam.reyes")],
  ["ctrl.akron@sample.example", "Riley Chen", "Controls lead", "controls", "a", "lead", boss("sam.reyes")],
  ["proc.akron@sample.example", "Jordan Blake", "Process engineering lead", "process_engineering", "a", "lead", boss("sam.reyes")],
  ["sup.filler@sample.example", "Taylor Moss", "Line lead, Filler line 1", "production", "a", "lead", boss("prod.akron")],
  ["sup.pack@sample.example", "Casey Lund", "Line lead, Packaging line 2", "production", "a", "lead", boss("prod.akron")],
  ["op.one@sample.example", "Alex Gray", "Operator", "production", "a", "individual", boss("sup.filler")],
  ["op.two@sample.example", "Jamie Fox", "Operator", "production", "a", "individual", boss("sup.filler")],
  ["op.three@sample.example", "Robin Sato", "Operator", "production", "a", "individual", boss("sup.pack")],
  ["tech.one@sample.example", "Devon Price", "Maintenance technician", "maintenance", "a", "individual", boss("maint.akron")],
  ["tech.two@sample.example", "Harper Cole", "Maintenance technician", "maintenance", "a", "individual", boss("maint.akron")],
  ["planner.akron@sample.example", "Quinn Ade", "Reliability engineer", "maintenance", "a", "individual", boss("maint.akron")],
  ["qe.one@sample.example", "Skyler Ng", "Quality engineer", "quality", "a", "individual", boss("qual.akron")],
  ["insp.one@sample.example", "Parker Voss", "Quality inspector", "quality", "a", "individual", boss("qual.akron")],
  ["ctrl.tech@sample.example", "Emerson Hale", "Controls engineer", "controls", "a", "individual", boss("ctrl.akron")],
  ["proc.eng@sample.example", "Rowan Ives", "Process engineer", "process_engineering", "a", "individual", boss("proc.akron")],
  ["ci.eng@sample.example", "Sage Whit", "CI engineer", "continuous_improvement", "a", "individual", boss("ci.lead")],
  ["npi.eng@sample.example", "Ellis Ward", "NPI engineer", "npi", "a", "individual", boss("npi.lead")],
  ["prod.dayton@sample.example", "Frankie Lowe", "Production manager", "production", "d", "manager", boss("lee.park")],
  ["maint.dayton@sample.example", "Hollis Ray", "Maintenance manager", "maintenance", "d", "manager", boss("lee.park")],
  ["qual.dayton@sample.example", "Indy Marsh", "Quality manager", "quality", "d", "manager", boss("lee.park")],
  ["ctrl.dayton@sample.example", "Kit Brandt", "Controls engineer", "controls", "d", "individual", boss("lee.park")],
  ["proc.dayton@sample.example", "Lane Ost", "Process engineer", "process_engineering", "d", "individual", boss("lee.park")],
  ["sup.extr@sample.example", "Marlow Finn", "Line lead, Extruders", "production", "d", "lead", boss("prod.dayton")],
  ["op.four@sample.example", "Nico Vale", "Operator", "production", "d", "individual", boss("sup.extr")],
  ["op.five@sample.example", "Oakley Dunn", "Operator", "production", "d", "individual", boss("sup.extr")],
  ["op.six@sample.example", "Peyton Roe", "Operator", "production", "d", "individual", boss("sup.extr")],
  ["tech.three@sample.example", "Reese Calder", "Maintenance technician", "maintenance", "d", "individual", boss("maint.dayton")],
  ["tech.four@sample.example", "Shiloh Penn", "Maintenance technician", "maintenance", "d", "individual", boss("maint.dayton")],
  ["qe.two@sample.example", "Tatum Lisle", "Quality engineer", "quality", "d", "individual", boss("qual.dayton")],
  ["insp.two@sample.example", "Val Munro", "Quality inspector", "quality", "d", "individual", boss("qual.dayton")],
  ["ci.dayton@sample.example", "Wren Ashby", "CI engineer", "continuous_improvement", "d", "individual", boss("ci.lead")],
  ["npi.dayton@sample.example", "Yael Stone", "NPI engineer", "npi", "d", "individual", boss("npi.lead")],
  ["vacant.qe", null, "Supplier quality engineer", "quality", "a", "individual", boss("qual.akron")],
];

const DOTTED: [string, string, string][] = [
  ["tech.one", "line", "line-a1"], ["tech.two", "line", "line-a2"], ["tech.three", "line", "line-d1"],
  ["qe.one", "project", "proj-cap-launch"], ["ctrl.tech", "line", "line-a1"], ["ci.eng", "area", "Packaging hall"],
];
const OWNS: [string, string, string][] = [
  ["sup.filler", "line", "line-a1"], ["sup.pack", "line", "line-a2"], ["sup.extr", "line", "line-d1"],
  ["maint.akron", "machine", "machine-a1-filler"], ["ctrl.akron", "area", "Controls, Akron"],
  ["qe.one", "process", "Incoming quality, Akron"], ["npi.lead", "launch", "Cap launch"],
  ["ci.eng", "area", "Packaging hall"], ["sam.reyes", "department", "dept-plant_leadership"],
];

const TARGETS: Targets = {
  plants: [{ id: "plant-akron", name: "Akron" }, { id: "plant-dayton", name: "Dayton" }],
  lines: [
    { id: "line-a1", name: "Filler line 1", plant_id: "plant-akron" }, { id: "line-a2", name: "Packaging line 2", plant_id: "plant-akron" },
    { id: "line-d1", name: "Extruder 1", plant_id: "plant-dayton" }, { id: "line-d2", name: "Extruder 2", plant_id: "plant-dayton" },
  ],
  machines: [{ id: "machine-a1-filler", name: "Filler", line_id: "line-a1" }],
  projects: [{ id: "proj-cap-launch", name: "Cap launch" }],
  teams: [], members: [],
};

const slugOf = (email: string) => email.split("@")[0];
const PLANT = { a: "plant-akron", d: "plant-dayton" } as const;

/** A fresh copy of the sample as GET /org would serve it to the admin (Dana Ortiz). */
export function sampleView(): OrgView {
  const targets = structuredClone(TARGETS);
  const departments: Department[] = DEPARTMENTS.map(([key, name]) => ({ id: `dept-${key}`, key, name, scope: "company", plant_id: null, hidden: false }));
  const labels = new Map([...targets.lines, ...targets.machines, ...targets.projects, ...departments].map((x) => [x.id, x.name]));
  const links = (rows: [string, string, string][], slug: string): LinkRef[] =>
    rows.filter(([s]) => s === slug).map(([, kind, id]) => ({ kind, target_id: id, label: labels.get(id) ?? id }));
  const names = new Map(PEOPLE.map(([e, name]) => [e, name]));
  const positions: PositionView[] = PEOPLE.map(([email, name, title, dept, plant, level, manager]) => {
    const slug = slugOf(email);
    return {
      id: `p-${slug}`, user_id: name ? `u-${slug}` : null, name, email: name ? email : null, joined: name ? true : null, title,
      department_id: `dept-${dept}`, plant_id: plant ? PLANT[plant] : null, level,
      reports_to_position_id: manager ? `p-${slugOf(manager)}` : null, manager_name: manager ? names.get(manager) ?? null : null,
      dotted_lines: links(DOTTED, slug), owns: links(OWNS, slug),
    };
  });
  return {
    me: { user_id: "u-dana.ortiz", position_id: "p-dana.ortiz", can_edit: true, sees_all: true },
    departments, positions, dotted_work: [], targets,
  };
}

/** The contract's functions (docs/org-contract.md) over the sample. The admin is Dana Ortiz. */
export class FakeOrg {
  readonly view = sampleView();
  private seat(userId: string) { return this.view.positions.find((p) => p.user_id === userId); }

  subtree(userId: string, directOnly = false): string[] {
    const start = this.seat(userId);
    if (!start) return [];
    const out: string[] = [];
    const queue = [start.id];
    const seen = new Set(queue);
    for (const node of queue) {
      for (const p of this.view.positions) {
        if (p.reports_to_position_id !== node || seen.has(p.id)) continue;
        seen.add(p.id);
        if (p.user_id) {
          out.push(p.user_id);
          if (directOnly) continue;
        }
        queue.push(p.id);
      }
    }
    return out;
  }
  canSee(viewer: string, person: string): boolean {
    return viewer === person || viewer === this.view.me.user_id || this.subtree(viewer).includes(person);
  }
  managerOf(userId: string): string | null {
    let p = this.seat(userId);
    const seen = new Set<string>();
    while (p?.reports_to_position_id && !seen.has(p.id)) {
      seen.add(p.id);
      const up: string = p.reports_to_position_id;
      p = this.view.positions.find((x) => x.id === up);
      if (p?.user_id) return p.user_id;
    }
    return null;
  }
  ownedBy(userId: string): LinkRef[] { return this.seat(userId)?.owns ?? []; }
  ownersOf(kind: string, targetId: string): string[] {
    return this.view.positions.filter((p) => p.user_id && p.owns.some((o) => o.kind === kind && o.target_id === targetId))
      .map((p) => p.user_id as string);
  }
  departmentOf(userId: string): Department | null {
    const p = this.seat(userId);
    return this.view.departments.find((d) => d.id === p?.department_id) ?? null;
  }
}
