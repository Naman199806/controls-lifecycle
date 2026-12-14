import assert from "node:assert/strict";
import { test } from "node:test";
import { configFromApi, groupBoard, linkFromApi, mapTeamIds, stepsFor, type ApiRouting } from "./server-map";

const me = { id: "u-me", name: "Mia" };
const api: ApiRouting = {
  teams: [
    { id: "t-maint", name: "Maintenance", lead_id: "u-lena", lead_name: "Lena", members: [{ user_id: "u-lena", name: "Lena" }, { user_id: "u-wes", name: "Wes" }] },
    { id: "t-ctl", name: "Controls", lead_id: null, lead_name: null, members: [] },
  ],
  rules: [{ id: "r1", position: 0, label: "servo fault", kinds: ["controls_check"], fault_patterns: ["F-4*"], team_id: "t-ctl", source: "Plant default" }],
  owners: [{ machine_id: "m1", team_id: "t-maint", shift_id: "*", owner_id: "u-wes", owner_name: "Wes", backup_id: "u-raj", backup_name: "Raj" }],
  settings: { escalation_minutes: 30, channels: { email: false, sms: false, chat: false }, shifts: [{ id: "day", label: "Day", start: "06:00", end: "14:00" }], unavailable: ["u-raj"] },
};

test("the plant's setup reads back as the screens' config, with everyone named on it as a person", () => {
  const c = configFromApi(api, me);
  assert.deepEqual(c.teams[0], { id: "t-maint", name: "Maintenance", lead_id: "u-lena", member_ids: ["u-lena", "u-wes"] });
  assert.deepEqual(c.owners[0], { machine_id: "m1", team_id: "t-maint", shift_id: "*", owner_id: "u-wes", backup_id: "u-raj" });
  assert.deepEqual(c.people.map((p) => p.name).sort(), ["Lena", "Mia", "Raj", "Wes"]);
  assert.deepEqual(c.unavailable, ["u-raj"]);
  assert.equal(c.settings.escalation_minutes, 30);
});

test("nothing changed, nothing saved", () => {
  const c = configFromApi(api, me);
  assert.deepEqual(stepsFor(c, structuredClone(c)), []);
});

test("an edit becomes the smallest set of saves, teams before the rules that name them", () => {
  const prev = configFromApi(api, me);
  const next = structuredClone(prev);
  next.teams.push({ id: "client-1", name: "Quality", lead_id: "u-wes", member_ids: ["u-wes"] });
  next.rules.push({ id: "client-r", label: "holds", kinds: ["quality_hold"], fault_patterns: [], team_id: "client-1", source: "Added by an admin" });
  next.settings.escalation_minutes = 15;
  next.owners[0] = { ...next.owners[0], backup_id: null };
  const steps = stepsFor(prev, next);
  assert.deepEqual(steps.map((s) => s.kind), ["team-create", "rules", "owner", "settings"]);
  const create = steps[0];
  assert.equal(create.kind === "team-create" && create.body.lead?.name, "Wes");
  assert.equal(create.kind === "team-create" && create.body.members.length, 0); // the lead is sent as the lead, not twice
  const owner = steps[2];
  assert.equal(owner.kind === "owner" && owner.body.backup, null);
  // the server gave the new team its own id: the rule that names the client id follows it
  const rules = steps[1].kind === "rules" ? steps[1].rules : [];
  assert.deepEqual(mapTeamIds(rules, new Map([["client-1", "srv-9"]])).map((r) => r.team_id), ["t-ctl", "srv-9"]);
});

test("a removed team is deleted after the rules that used it are saved", () => {
  const prev = configFromApi(api, me);
  const next = structuredClone(prev);
  next.teams = next.teams.filter((t) => t.id !== "t-ctl");
  next.rules = [];
  assert.deepEqual(stepsFor(prev, next).map((s) => s.kind), ["rules", "team-delete"]);
});

test("a renamed team or a new member is an update to that team", () => {
  const prev = configFromApi(api, me);
  const next = structuredClone(prev);
  next.teams[1] = { ...next.teams[1], name: "Controls and PLC", member_ids: ["u-me"] };
  const [s] = stepsFor(prev, next);
  assert.equal(s.kind, "team-update");
  assert.deepEqual(s.kind === "team-update" && s.body.members, [{ user_id: "u-me", name: "Mia" }]);
});

test("a link keeps its id for switching it off; only a new link has its token", () => {
  const listed = linkFromApi({ id: "L1", kind: "guest", ticket_id: "t1", label: "OEM tech", created_at: "2026-12-14T09:00:00Z", expires_at: "2026-12-17T09:00:00Z" });
  assert.equal(listed.token, "L1");
  assert.equal(listed.id, "L1");
  const fresh = linkFromApi({ id: "L2", kind: "board", ticket_id: null, label: "Shift board", created_at: null, expires_at: null, token: "rk_abc" }, "Mia");
  assert.equal(fresh.token, "rk_abc");
  assert.equal(fresh.id, "L2");
});

test("the public board groups open items by team and counts the unassigned", () => {
  const g = groupBoard([
    { id: "1", number: 1001, title: "a", priority: "high", status: "new", team: "Controls", machine: null, assignees: "" },
    { id: "2", number: 1002, title: "b", priority: "low", status: "todo", team: "Controls", machine: "Capper", assignees: "Wes" },
    { id: "3", number: 1003, title: "c", priority: "urgent", status: "new", team: null, machine: null, assignees: "" },
  ]);
  assert.deepEqual(g.map((x) => [x.team, x.items.length, x.unassigned]), [["Controls", 2, 1], ["No team yet", 1, 1]]);
});
