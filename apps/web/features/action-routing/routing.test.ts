import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTicket, checkMove } from "../tickets/logic";
import type { Person, Ticket } from "../tickets/types";
import { demoConfig } from "../teams/seed";
import { RoutingError, accept, canClose, escalate, handBack, handOff, pendingSignoffs, reassign, releaseSignoff, routeNew, take, type Ctx } from "./actions";
import { minutesToEscalation, nextEscalation } from "./escalation";
import { checkRemoveTeam, checkRule, matchRule, patternMatches, routeTicket, shiftAt, TEAM_IDS } from "./rules";

const me: Person = { id: "me", name: "You" };
const ravi: Person = { id: "u-ravi", name: "Ravi Menon" };
const dev: Person = { id: "u-dev", name: "Dev Patel" };
const lead: Person = { id: "u-lead", name: "Priya Raman" };
const lena: Person = { id: "u-lena", name: "Lena Fischer" };
const sam: Person = { id: "u-sam", name: "Sam Okafor" };
const outsider: Person = { id: "u-nobody", name: "Out Sider" };

const at = (h: number, m = 0, extra = 0) => new Date(2026, 11, 14, h, m + extra);
let n = 0;
const nid = () => `id-${++n}`;
const ctx = (by: Person, when: Date, over: Partial<Ctx> = {}): Ctx => ({ by, at: when, cfg: demoConfig(), newId: nid, ...over });
const make = (o: Partial<Parameters<typeof buildTicket>[0]> = {}): Ticket =>
  buildTicket({ title: "Filler stops", owner: lead, machine_id: "mach-filler", machine_name: "Filler PLC cell", line_id: "line-a1", line_name: "Filler line 1", ...o }, [], me, at(23).toISOString(), nid);
const input = (o: Record<string, unknown> = {}) => ({ kind: "work_order" as const, fault_code: null, machine_id: "mach-filler", machine_name: "Filler PLC cell", at: at(23), ...o });

test("fault code patterns: * matches any tail, case ignored", () => {
  assert.ok(patternMatches("F-4*", "f-401"));
  assert.ok(!patternMatches("F-4*", "F-501"));
  assert.ok(patternMatches("COMMLOSS", "commloss"));
  assert.ok(!patternMatches("", "F-4"));
});

test("fault families map to a team: servo and PLC to Controls, mechanical to Maintenance, reject to Quality, hold to Rework", () => {
  const cfg = demoConfig();
  const team = (code: string | null, kind: Ticket["kind"] = "work_order") => routeTicket(input({ fault_code: code, kind }), cfg)!.team.id;
  assert.equal(team("F-412"), TEAM_IDS.controls);
  assert.equal(team("SERVO_OVERLOAD"), TEAM_IDS.controls);
  assert.equal(team("COMMLOSS"), TEAM_IDS.controls);
  assert.equal(team("MECH_JAM"), TEAM_IDS.maintenance);
  assert.equal(team("REJECT_RATE"), TEAM_IDS.quality);
  assert.equal(team("HOLD_PARTS"), TEAM_IDS.rework);
  assert.equal(team(null), TEAM_IDS.maintenance);
  assert.equal(team(null, "quality_hold"), TEAM_IDS.quality);
  assert.equal(team(null, "rework"), TEAM_IDS.rework);
});

test("a fault code nobody has a rule for goes to the default team, and the reason says so", () => {
  const r = routeTicket(input({ fault_code: "ZZ-9", kind: "follow_up" }), demoConfig())!;
  assert.equal(r.team.id, TEAM_IDS.maintenance);
  assert.match(r.reason, /no rule matched/);
});

test("shifts: night crosses midnight", () => {
  const s = demoConfig().shifts;
  assert.equal(shiftAt(s, at(23))!.id, "night");
  assert.equal(shiftAt(s, at(3))!.id, "night");
  assert.equal(shiftAt(s, at(6))!.id, "day");
  assert.equal(shiftAt(s, at(14))!.id, "evening");
});

test("inside the team: the machine's owner on the current shift, with the reason", () => {
  const r = routeTicket(input({ fault_code: "F-412" }), demoConfig())!;
  assert.equal(r.person?.id, "u-ravi");
  assert.equal(r.role, "owner");
  assert.equal(r.reason, "Controls · Ravi (owns Filler PLC cell, night shift) · rule: servo fault F-4xx");
});

test("another shift, another owner", () => {
  const r = routeTicket(input({ fault_code: "F-412", at: at(9) }), demoConfig())!;
  assert.equal(r.person?.id, "u-dev");
});

test("owner off today: the backup; backup off too: the team lead; nobody at all: unassigned", () => {
  const cfg = demoConfig();
  cfg.unavailable = ["u-ravi"];
  let r = routeTicket(input({ fault_code: "F-412" }), cfg)!;
  assert.deepEqual([r.person?.id, r.role], ["u-dev", "backup"]);
  assert.match(r.reason, /Dev \(backup for Filler PLC cell, night shift\)/);
  cfg.unavailable = ["u-ravi", "u-dev"];
  r = routeTicket(input({ fault_code: "F-412" }), cfg)!;
  assert.deepEqual([r.person?.id, r.role], ["u-lead", "lead"]);
  assert.match(r.reason, /Priya \(team lead\)/);
  cfg.unavailable = ["u-ravi", "u-dev", "u-lead"];
  r = routeTicket(input({ fault_code: "F-412" }), cfg)!;
  assert.equal(r.person, null);
  assert.match(r.reason, /nobody on duty yet/);
});

test("a machine nobody owns in that team goes to the team lead", () => {
  const r = routeTicket(input({ fault_code: "F-412", machine_id: "mach-air" }), demoConfig())!;
  assert.deepEqual([r.person?.id, r.role], ["u-lead", "lead"]);
});

test("rules: first match wins; a rule needs a name, a team and a kind or pattern", () => {
  const cfg = demoConfig();
  assert.equal(matchRule(cfg.rules, "quality_hold", "F-412")!.id, "r-hold");
  assert.equal(matchRule(cfg.rules, "follow_up", null), null);
  assert.ok(checkRule({ label: "", kinds: [], fault_patterns: ["X*"], team_id: TEAM_IDS.controls }, cfg.teams));
  assert.ok(checkRule({ label: "x", kinds: [], fault_patterns: [], team_id: TEAM_IDS.controls }, cfg.teams));
  assert.ok(checkRule({ label: "x", kinds: [], fault_patterns: ["X*"], team_id: "gone" }, cfg.teams));
  assert.equal(checkRule({ label: "x", kinds: [], fault_patterns: ["X*"], team_id: TEAM_IDS.controls }, cfg.teams), null);
  assert.match(checkRemoveTeam(TEAM_IDS.controls, cfg.rules)!, /routing rule/);
  assert.equal(checkRemoveTeam(TEAM_IDS.production, cfg.rules), null);
});

test("routing a new ticket sets the team, the person, the reason and the history", () => {
  const t = routeNew(make({ fault_code: "F-412", priority: "high" }), ctx(me, at(23)));
  assert.equal(t.team, "Controls");
  assert.equal(t.assignees[0].id, "u-ravi");
  assert.equal(t.status, "todo");
  assert.match(t.routing!.reason, /rule: servo fault F-4xx/);
  assert.match(t.activity.at(-1)!.text, /Routed to Controls/);
  assert.equal(t.routing!.accepted_at, null);
});

test("accept: only the person it was offered to; the others take it over", () => {
  const t = routeNew(make({ fault_code: "F-412" }), ctx(me, at(23)));
  assert.throws(() => accept(t, ctx(dev, at(23, 5))), (e) => e instanceof RoutingError && e.code === "ROUTING_NOT_YOURS");
  const a = accept(t, ctx(ravi, at(23, 5)));
  assert.equal(a.routing!.accepted_by!.id, "u-ravi");
  assert.match(a.activity.at(-1)!.text, /Ravi Menon took it/);
  assert.throws(() => take(a, ctx(dev, at(23, 6))), (e) => e instanceof RoutingError && e.code === "ROUTING_ALREADY_ACCEPTED");
});

test("take: team members only", () => {
  const t = routeNew(make({ fault_code: "F-412" }), ctx(me, at(23), { cfg: (() => { const c = demoConfig(); c.unavailable = ["u-ravi", "u-dev", "u-lead"]; return c; })() }));
  assert.equal(t.assignees.length, 0);
  assert.throws(() => take(t, ctx(outsider, at(23, 1))), (e) => e instanceof RoutingError && e.code === "ROUTING_NOT_ON_TEAM");
  const taken = take(t, ctx(dev, at(23, 1)));
  assert.equal(taken.assignees[0].id, "u-dev");
  assert.ok(taken.routing!.accepted_at);
});

test("hand back needs a reason, skips that person next, and lands on the backup", () => {
  const t = routeNew(make({ fault_code: "F-412" }), ctx(me, at(23)));
  assert.throws(() => handBack(t, "  ", ctx(ravi, at(23, 2))), (e) => e instanceof RoutingError && e.code === "ROUTING_REASON_REQUIRED");
  assert.throws(() => handBack(t, "no", ctx(outsider, at(23, 2))), (e) => e instanceof RoutingError && e.code === "ROUTING_NOT_YOURS");
  const h = handBack(t, "I am on the other line", ctx(ravi, at(23, 2)));
  assert.equal(h.assignees[0].id, "u-dev");
  assert.deepEqual(h.routing!.declined, ["u-ravi"]);
  assert.equal(h.routing!.accepted_at, null);
  assert.equal(h.activity.at(-1)!.note, "Reason: I am on the other line");
});

test("reassign: lead only, reason required, to a team member", () => {
  const t = routeNew(make({ fault_code: "F-412" }), ctx(me, at(23)));
  assert.throws(() => reassign(t, dev, "x", ctx(ravi, at(23, 3))), (e) => e instanceof RoutingError && e.code === "ROUTING_LEAD_ONLY");
  assert.throws(() => reassign(t, dev, "", ctx(lead, at(23, 3))), (e) => e instanceof RoutingError && e.code === "ROUTING_REASON_REQUIRED");
  assert.throws(() => reassign(t, lena, "x", ctx(lead, at(23, 3))), (e) => e instanceof RoutingError && e.code === "ROUTING_NOT_ON_TEAM");
  const r = reassign(t, dev, "Ravi is in training", ctx(lead, at(23, 3)));
  assert.equal(r.assignees[0].id, "u-dev");
  assert.equal(r.activity.at(-1)!.note, "Reason: Ravi is in training");
  const admin = reassign(t, dev, "admin override", ctx(outsider, at(23, 3), { admin: true }));
  assert.equal(admin.assignees[0].id, "u-dev");
});

test("escalation: high priority, not accepted in 30 minutes: backup, then lead, then the line owner", () => {
  const t = routeNew(make({ fault_code: "F-412", priority: "high" }), ctx(me, at(23)));
  const cfg = demoConfig();
  assert.equal(nextEscalation(t, cfg, at(23, 29)), null);
  assert.equal(minutesToEscalation(t, cfg, at(23, 10)), 20);
  const s1 = nextEscalation(t, cfg, at(23, 30))!;
  assert.deepEqual([s1.level, s1.role, s1.to.id], [1, "backup", "u-dev"]);
  const e1 = escalate(t, ctx(me, at(23, 30))).ticket;
  assert.equal(e1.assignees[0].id, "u-dev");
  assert.equal(nextEscalation(e1, cfg, at(23, 31)), null);
  const s2 = nextEscalation(e1, cfg, at(23, 59, 1))!;
  assert.deepEqual([s2.level, s2.role], [2, "lead"]);
  const e2 = escalate(e1, ctx(me, at(23, 59, 1))).ticket;
  assert.equal(e2.routing!.escalation_level, 2);
  assert.equal(e2.assignees[0].id, "u-lead");
});

test("escalation never fires for accepted, low priority or closed items", () => {
  const cfg = demoConfig();
  const t = routeNew(make({ fault_code: "F-412", priority: "high" }), ctx(me, at(23)));
  assert.equal(nextEscalation(accept(t, ctx(ravi, at(23, 5))), cfg, at(23, 59)), null);
  const low = routeNew(make({ fault_code: "F-412", priority: "normal" }), ctx(me, at(23)));
  assert.equal(nextEscalation(low, cfg, at(23, 59)), null);
  assert.equal(nextEscalation({ ...t, status: "done" }, cfg, at(23, 59)), null);
  assert.equal(minutesToEscalation(low, cfg, at(23, 5)), null);
});

test("the plant can change the escalation window", () => {
  const cfg = demoConfig();
  cfg.settings.escalation_minutes = 10;
  const t = routeNew(make({ fault_code: "F-412", priority: "urgent" }), ctx(me, at(23), { cfg }));
  assert.equal(nextEscalation(t, cfg, at(23, 9)), null);
  assert.equal(nextEscalation(t, cfg, at(23, 10))!.level, 1);
});

test("hand-off with sign-off: the item moves to Quality, cannot close until released, then returns to Controls", () => {
  const t0 = accept(routeNew(make({ fault_code: "F-412" }), ctx(me, at(23))), ctx(ravi, at(23, 2)));
  const t1 = handOff(t0, { team_id: TEAM_IDS.quality, mode: "signoff", label: "Quality release of the first parts", note: "Parts 1 to 12 are on the cart" }, ctx(ravi, at(23, 20)));
  assert.equal(t1.team, "Quality");
  assert.equal(t1.routing!.return_to!.team_id, TEAM_IDS.controls);
  assert.equal(pendingSignoffs(t1).length, 1);
  assert.equal(canClose(t1), false);
  assert.ok(t1.activity.some((a) => a.note === "Parts 1 to 12 are on the cart"));
  assert.ok(t1.activity.length > t0.activity.length, "history is kept and extended");
  const blocked = checkMove(t1, "done");
  assert.ok(!blocked.ok && blocked.code === "TICKET_SIGNOFF_REQUIRED");
  const so = t1.routing!.signoffs[0];
  assert.throws(() => releaseSignoff(t1, so.id, ctx(ravi, at(23, 40))), (e) => e instanceof RoutingError && e.code === "ROUTING_SIGNOFF_TEAM_ONLY");
  const t2 = releaseSignoff(t1, so.id, ctx(lena, at(23, 40)));
  assert.equal(canClose(t2), true);
  assert.equal(t2.team, "Controls");
  assert.equal(t2.routing!.return_to, null);
  assert.deepEqual(checkMove(t2, "done"), { ok: true });
});

test("send to Rework moves the item without a sign-off and keeps the context", () => {
  const t = routeNew(make({ kind: "quality_hold", machine_id: "mach-wrap", machine_name: "Case wrapper" }), ctx(me, at(10)));
  assert.equal(t.team, "Quality");
  assert.equal(pendingSignoffs(t).length, 1, "a quality hold needs Quality to release it");
  const s = handOff(t, { team_id: TEAM_IDS.rework, mode: "send" }, ctx(lena, at(11)));
  assert.equal(s.team, "Rework");
  assert.equal(s.routing!.return_to, null);
  assert.equal(s.routing!.signoffs.length, 1);
  assert.throws(() => handOff(s, { team_id: TEAM_IDS.rework, mode: "send" }, ctx(lena, at(11, 5))), (e) => e instanceof RoutingError && e.code === "ROUTING_SAME_TEAM");
});

test("a quality hold cannot close until Quality releases it", () => {
  const t = routeNew(make({ kind: "quality_hold", machine_id: "mach-wrap", machine_name: "Case wrapper" }), ctx(me, at(10)));
  assert.ok(!checkMove(t, "done").ok);
  const released = releaseSignoff(t, t.routing!.signoffs[0].id, ctx(sam, at(12)));
  assert.deepEqual(checkMove(released, "done"), { ok: true });
});
