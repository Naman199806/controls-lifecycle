import { expect, test } from "@playwright/test";
import { api, expectRefused, plantAndLines, type Api, type Department } from "./people";

/**
 * Brief 271, part 2: the permission matrix's required approvers on the real API (docs/permissions.md,
 * packages/store/src/store/permissions.py `_APPROVERS`). One test per controlled section row. Each shows the floor in
 * both places the API keeps it:
 *
 *  - an admin cannot take the floor role off the row (a safety rule, answered in words), and nobody else can change
 *    the matrix at all;
 *  - a real change to that kind of section is not published until the floor team has approved, a person outside that
 *    team is refused when they try to answer for it, and the person who asked cannot answer for anyone.
 *
 * Everybody is a seeded plain member of the demo plant (tests/stack/people.py), signed in as the API sees them: no
 * admin pass, no mock. Fixed rules, no AI, synthetic data only.
 */
type Row = {
  action: string;               // the matrix row
  floor: string;                // the role the matrix will not let anyone remove
  team: string;                 // the routing team that role answers for
  where: "line" | "machine";    // which line-book page carries the section
  section: string;              // the line-book section type
  kind: "table" | "checklist";
};
const ROWS: Row[] = [
  { action: "line_book.approve.settings", floor: "controls", team: "Controls", where: "line", section: "settings", kind: "table" },
  { action: "line_book.approve.recipe", floor: "quality", team: "Quality", where: "line", section: "recipe", kind: "table" },
  { action: "line_book.approve.safety", floor: "quality", team: "Quality", where: "line", section: "safety", kind: "checklist" },
  { action: "line_book.approve.quality_spec", floor: "quality", team: "Quality", where: "line", section: "quality_spec", kind: "table" },
  { action: "line_book.approve.sop_steps", floor: "quality", team: "Quality", where: "line", section: "sop_steps", kind: "checklist" },
  { action: "line_book.approve.plc_version", floor: "controls", team: "Controls", where: "machine", section: "plc_version", kind: "table" },
  { action: "line_book.approve.substitution_bom", floor: "maintenance", team: "Maintenance", where: "machine", section: "substitution", kind: "table" },
];
/** Who answers for each team in the seed (EHS has nobody: an admin answers for an empty team). */
const PERSON: Record<string, Department | "owner"> = {
  Production: "production", Quality: "quality", Controls: "controls", Maintenance: "maintenance",
  Engineering: "process_engineering", EHS: "owner",
};
const NAME: Record<string, string> = {
  production: "Marta Kowal", quality: "Lena Brandt", controls: "Ravi Menon", maintenance: "Dev Okafor",
  process_engineering: "Ines Duarte", continuous_improvement: "Sam Whitaker", plant_leadership: "Priya Raman",
  owner: "Demo Owner",
};
const RUN = Date.now().toString(36);

test.describe.configure({ mode: "serial" });

let owner: Api;
let plantId = "";
let lineId = "";
let machineId = "";
test.beforeAll(async () => {
  owner = await api("owner");
  const found = await plantAndLines(owner);
  plantId = found.plantId;
  lineId = found.lines[0].id;
  const machines = await owner.get(`/lines/${lineId}/machines`);
  machineId = (machines.body.items ?? machines.body)[0].id;
});

test("the matrix lists every approver row with the floor role locked", async () => {
  const m = await owner.get("/settings/permissions");
  expect(m.status).toBe(200);
  for (const row of ROWS) {
    const r = m.body.matrix.find((x: any) => x.action === row.action);
    expect(r, row.action).toBeTruthy();
    const locked = Object.entries<any>(r.roles).filter(([, c]) => c.locked).map(([role]) => role);
    expect(locked, row.action).toEqual([row.floor]);
    expect(r.roles[row.floor].allowed, row.action).toBe(true);
  }
});

for (const row of ROWS) {
  test.describe(row.action, () => {
    test("nobody can take the floor role off, and only an admin can change the matrix", async () => {
      // The admin is refused, in words, and the matrix stays as it was.
      const refused = await owner.put("/settings/permissions", { overrides: [{ action: row.action, role: row.floor }] });
      expect(refused.status, JSON.stringify(refused.body)).toBe(422);
      expect(String(refused.body?.error?.message ?? refused.body?.detail)).toMatch(/safety rule/i);
      const after = await owner.get("/settings/permissions");
      expect(after.body.matrix.find((x: any) => x.action === row.action).roles[row.floor].allowed).toBe(true);

      // The person whose role it is cannot loosen or tighten anything: the matrix is admin-only.
      const floorPerson = await api(PERSON[row.team] as Department);
      expectRefused(await floorPerson.put("/settings/permissions", { overrides: [] }), /only a plant admin/i);
    });

    test("a change is not published until the floor team has approved", async () => {
      const asker = await api("continuous_improvement");
      const path = row.where === "line" ? `/lines/${lineId}/book` : `/machines/${machineId}/book`;
      const page = await asker.get(path);
      expect(page.status).toBe(200);
      const section = page.body.sections.find((s: any) => s.type === row.section);
      expect(section, `${row.section} on the ${row.where} page`).toBeTruthy();
      test.fixme(!section.team_names.includes(row.team),
        `${row.action} makes ${row.floor} the floor, but the line book asks ${section.team_names.join(" and ")} to approve a ` +
        `${row.section} change. The two rule tables disagree: see the PR's open questions.`);

      const content = row.kind === "checklist"
        ? { items: [{ text: `Journey ${RUN} ${row.section}`, done: false }] }
        : { columns: section.content.columns, rows: [Object.fromEntries(section.content.columns.map((c: any, i: number) => [c.key, i === 0 ? `Journey ${RUN}` : "1"]))] };
      const made = await asker.post(`/book/sections/${section.id}/changes`,
        { content, reason: `Journey ${RUN}: the floor must approve`, submit: true, your_name: NAME.continuous_improvement });
      expect(made.status, JSON.stringify(made.body)).toBe(201);
      const id = made.body.id as string;
      expect(made.body.status).toBe("in_review");
      const teams = made.body.teams as { team_id: string; name: string; state: string }[];
      const floor = teams.find((t) => t.name === row.team)!;
      expect(floor, `${row.team} is a required team`).toBeTruthy();

      const decide = async (who: Department | "owner", teamId: string, decision = "approve") => {
        const a = await api(who);
        return a.post(`/book/changes/${id}/decisions`, { team_id: teamId, decision, your_name: NAME[who] });
      };

      // Every other required team approves: the change still waits for the floor team.
      for (const t of teams.filter((x) => x.name !== row.team)) {
        const ok = await decide(PERSON[t.name] as Department | "owner", t.team_id);
        expect(ok.status, `${t.name}: ${JSON.stringify(ok.body)}`).toBe(200);
      }
      const waiting = await asker.get(`/book/changes/${id}`);
      expect(waiting.body.status).toBe("in_review");
      expect(waiting.body.teams.find((t: any) => t.name === row.team).state).toBe("pending");

      // Someone outside the floor team cannot answer for it; neither can the person who asked.
      const outsider = await decide("plant_leadership", floor.team_id);
      expectRefused(outsider, /team's lead or members decide for the team/i);
      const self = await decide("continuous_improvement", floor.team_id);
      expect(self.status, JSON.stringify(self.body)).toBeGreaterThanOrEqual(400);
      expect(String(self.body?.error?.message ?? self.body?.detail)).toMatch(/another person decides/i);
      expect((await asker.get(`/book/changes/${id}`)).body.status).toBe("in_review");

      // The floor team's own person approves, and only then is it published.
      const done = await decide(PERSON[row.team] as Department, floor.team_id);
      expect(done.status, JSON.stringify(done.body)).toBe(200);
      expect(done.body.status).toMatch(/approved|published/);
    });
  });
}
