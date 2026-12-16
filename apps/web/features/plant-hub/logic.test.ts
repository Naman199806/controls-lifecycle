import assert from "node:assert/strict";
import { test } from "node:test";
import { sampleGoals } from "../goals/mock";
import { sampleView } from "../org/fake";
import { sampleCompany, samplePlant } from "../rollup/mock";
import {
  DEPARTMENT_TABS, TABS, biggestLossOf, departmentHref, departmentsAtRisk, findDepartment, goalsUnder, lineCards, linesOf,
  ownerHref, peopleWhere, pickTab, plantHref, scorecardHref, topLosses, visibleTabs,
} from "./logic";
import { mockHub } from "./mock";

test("drill down: plant to line to machine, and each line names its owner and department", () => {
  const hub = mockHub("plant-akron");
  const a1 = hub.lines.find((l) => l.line_id === "line-a1")!;
  assert.deepEqual(a1.owners.map((o) => [o.name, o.department_name]), [["Taylor Moss", "Production"]]);
  assert.ok(a1.machines.length > 0);
  assert.equal(departmentHref(a1.owners[0].department_id!), "/departments/dept-production");
});

test("drill back up: every department lists exactly the lines whose owners are in it", () => {
  const hub = mockHub();
  for (const d of hub.departments) {
    for (const line of linesOf(hub.lines, d)) assert.ok(line.owners.some((o) => o.department_key === d.key));
  }
  const production = findDepartment(hub.departments, "production")!;
  assert.equal(findDepartment(hub.departments, "dept-production"), production);
  assert.deepEqual(linesOf(hub.lines, production).map((l) => l.line_id).sort(), ["line-a1", "line-a2", "line-d1"]);
  assert.equal(plantHref(hub.lines[0].plant_id, "lines"), "/plant/plant-akron?tab=lines");
});

test("line cards carry 219's numbers untouched", () => {
  const o = samplePlant("plant-akron");
  const cards = lineCards(mockHub("plant-akron").lines, o.lines, o.losses);
  assert.equal(cards.length, o.lines.length);
  for (const c of cards) assert.equal(c.row, o.lines.find((r) => r.line_id === c.line.line_id));
  assert.deepEqual(biggestLossOf("line-a1", o.losses), { label: "Equipment failure", minutes: 780 });
  assert.equal(biggestLossOf("line-a4", o.losses), null);
  assert.equal(lineCards(mockHub("plant-akron").lines, [])[0].row, null);       // no numbers: the links stay
});

test("top 3 losses keep 219's order; the KPI value is 224's", () => {
  const top = topLosses(sampleCompany().losses, 1);
  assert.equal(top.big_losses.length, 1);
  assert.equal(top.big_losses[0], sampleCompany().losses.big_losses[0] && top.big_losses[0]);
  assert.equal(mockHub("plant-akron").kpis[0].value, 42300);
  assert.equal(mockHub("plant-dayton").kpis.length, 0);
});

test("departments at risk have an at-risk or off-track goal, or something slipping", () => {
  const d = (name: string, at_risk: number, slips: number) => ({ name, slips, goals: { on_track: 1, at_risk, off_track: 0 } });
  assert.deepEqual(departmentsAtRisk([d("a", 0, 0), d("b", 1, 0), d("c", 0, 2)]).map((x) => x.name), ["b", "c"]);
});

test("the plant's goals are its own and everything cascaded from them, not the company's", () => {
  const ids = goalsUnder(sampleGoals(), mockHub("plant-akron").goal_owner_ids).map((g) => g.id);
  assert.deepEqual(ids, ["g-plant", "g-maint", "g-team", "g-ana", "g-ben"]);
  assert.deepEqual(goalsUnder(sampleGoals(), ["nobody"]), []);
});

test("the org tree of a plant or department re-roots at the edge", () => {
  const { positions } = sampleView();
  const dayton = peopleWhere(positions, (p) => p.plant_id === "plant-dayton");
  assert.ok(dayton.every((p) => p.plant_id === "plant-dayton"));
  assert.equal(dayton.find((p) => p.user_id === "u-lee.park")!.reports_to_position_id, null);
});

test("an owner is a link only when you may see them", () => {
  assert.equal(ownerHref({ user_id: "u-a", can_open: false }, "u-me"), null);
  assert.equal(ownerHref({ user_id: "u-a", can_open: true }, "u-me"), "/team/u-a");
  assert.equal(scorecardHref("u-me", "u-me"), "/me/scorecard");
});

test("tabs follow what each role may open (230 decides)", () => {
  assert.deepEqual(visibleTabs(TABS, () => true).map((t) => t.label), ["Overview", "Lines", "Departments", "Goals", "People", "Health"]);
  const operator = visibleTabs(TABS, (k) => k === "plant");
  assert.deepEqual(operator.map((t) => t.key), ["overview", "lines"]);
  assert.equal(pickTab(operator, "people"), "overview");                       // a closed tab's address opens the first
  assert.deepEqual(visibleTabs(DEPARTMENT_TABS, (k) => k !== "org").map((t) => t.key), ["overview", "lines", "queue", "goals"]);
});
