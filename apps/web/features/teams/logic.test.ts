import assert from "node:assert/strict";
import { test } from "node:test";
import { RoutingError, routeNew, type Ctx } from "../action-routing/actions";
import { TEAM_IDS } from "../action-routing/rules";
import { buildTicket } from "../tickets/logic";
import type { Person, Ticket } from "../tickets/types";
import {
  boardGroups, canShareWithGuest, channelState, cmmsRef, digestFor, guestExpiry, guestView, linkState, machineOpenItems, myTeamWork, newToken,
  queueState, rebalance, teamQueue, workload, type AccessLink,
} from "./logic";
import { demoConfig } from "./seed";

void RoutingError;
const me: Person = { id: "me", name: "You" };
const boss: Person = { id: "u-lead", name: "Priya Raman" };
const NOW = new Date(2026, 11, 14, 23, 0);
let n = 0;
const nid = () => `i${++n}`;
const cfg = demoConfig();
const ctx: Ctx = { by: me, at: NOW, cfg, newId: nid };
const mk = (o: Partial<Parameters<typeof buildTicket>[0]> = {}, routed = true): Ticket => {
  const t = buildTicket({ title: "Servo fault", owner: boss, machine_id: "mach-filler", machine_name: "Filler", line_id: "line-a1", fault_code: "F-412", ...o }, [], me, NOW.toISOString(), nid);
  return routed ? routeNew(t, ctx) : t;
};
const day = "2026-12-14";

test("the queue: unassigned first, then priority, then due date", () => {
  const gone = { ...cfg, unavailable: ["u-ravi", "u-dev", "u-lead"] };
  const un = routeNew(buildTicket({ title: "A", owner: boss, machine_id: "mach-filler", fault_code: "F-412", priority: "low" }, [], me, NOW.toISOString(), nid), { ...ctx, cfg: gone });
  const urgent = mk({ title: "B", priority: "urgent" });
  const high = mk({ title: "C", priority: "high", due_on: "2026-12-15" });
  const highSooner = mk({ title: "D", priority: "high", due_on: "2026-12-14" });
  const other = mk({ title: "E", fault_code: "MECH_JAM", machine_id: "mach-wrap" });
  const q = teamQueue([urgent, high, un, highSooner, other], { id: TEAM_IDS.controls }, cfg.teams);
  assert.deepEqual(q.map((t) => t.title), ["A", "B", "D", "C"]);
  assert.equal(queueState(q[0]), "unassigned");
  assert.equal(queueState(q[1]), "offered");
});

test("closed items leave the queue; an old ticket with only a team name still lands in that team's queue", () => {
  const old = mk({ team: "Quality" }, false);
  assert.equal(teamQueue([old], { id: TEAM_IDS.quality }, cfg.teams).length, 1);
  assert.equal(teamQueue([{ ...mk(), status: "done" }], { id: TEAM_IDS.controls }, cfg.teams).length, 0);
  assert.equal(queueState(old), "unassigned");
});

test("my work on a phone: what I hold, then what my teams have not taken", () => {
  const mine = mk({ title: "mine", assignees: [me] }, false);
  const free = routeNew(buildTicket({ title: "free", owner: boss, fault_code: "F-412", machine_id: "mach-air" }, [], me, NOW.toISOString(), nid), { ...ctx, cfg: { ...cfg, unavailable: ["u-lead"] } });
  const notMine = mk({ title: "quality", kind: "quality_hold", fault_code: null }, true);
  const w = myTeamWork([mine, free, notMine], me, cfg.teams, day);
  assert.deepEqual(w.mine.map((t) => t.title), ["mine"]);
  assert.deepEqual(w.open.map((t) => t.title), ["free"]);
});

test("workload counts open items per team, shift and person; unassigned counts against nobody", () => {
  const a = mk({ title: "a" });
  const b = mk({ title: "b", priority: "high", due_on: "2026-12-10" });
  const rows = workload([a, b, { ...mk(), status: "done" }], cfg, day).filter((r) => r.team_id === TEAM_IDS.controls);
  assert.equal(rows.length, 1);
  assert.deepEqual([rows[0].shift_id, rows[0].person?.id, rows[0].open, rows[0].overdue, rows[0].high], ["night", "u-ravi", 2, 1, 1]);
});

test("rebalance moves the least urgent, not-started items from the busiest to the least busy member, never to someone off today", () => {
  const items = [1, 2, 3, 4].map((i) => mk({ title: `t${i}`, priority: i === 1 ? "high" : "low" }));
  const team = cfg.teams.find((x) => x.id === TEAM_IDS.controls)!;
  const moves = rebalance(items, team, cfg);
  assert.ok(moves.length >= 1);
  assert.ok(moves.every((m) => m.from.id === "u-ravi" && m.to.id !== "u-ravi"));
  assert.ok(moves[0].ticket.priority === "low", "the urgent one stays");
  const away = rebalance(items, team, { ...cfg, unavailable: ["u-dev", "me", "u-lead"] });
  assert.deepEqual(away, [], "nobody free to take it");
});

test("the shift board lists open items by team and leaves restricted ones off the screen", () => {
  const a = mk({ title: "a" });
  const r = mk({ title: "hidden", restricted: true });
  const groups = boardGroups([a, r], cfg, day);
  const controls = groups.find((g) => g.team.id === TEAM_IDS.controls)!;
  assert.deepEqual(controls.items.map((t) => t.title), ["a"]);
  assert.equal(groups.length, cfg.teams.length);
});

test("digest: counts first, then the top items, and no restricted ticket", () => {
  const d = digestFor([mk({ title: "a" }), mk({ title: "secret", restricted: true })], cfg.teams.find((x) => x.id === TEAM_IDS.controls)!, cfg.teams, day, "night shift");
  assert.equal(d.subject, "Controls digest · night shift");
  assert.match(d.lines[0], /1 open, 0 unassigned/);
  assert.ok(!d.lines.join("\n").includes("secret"));
});

test("channels: in-app always; the rest only when switched on and configured, and never from the demo", () => {
  const off = { channels: { email: false, sms: false, chat: false } };
  const on = { channels: { email: true, sms: true, chat: true } };
  assert.equal(channelState("in_app", off, {}, true), "sends");
  assert.equal(channelState("email", off, { email: true }, false), "off");
  assert.equal(channelState("email", on, {}, false), "preview");
  assert.equal(channelState("email", on, { email: true }, false), "sends");
  assert.equal(channelState("chat", on, { chat: true }, true), "preview");
});

test("board and guest links: ok, expired, revoked, unknown", () => {
  const link: AccessLink = { token: "t", kind: "guest", ticket_id: "x", label: "OEM", created_at: NOW.toISOString(), created_by: "me", expires_at: guestExpiry(NOW, 3), revoked_at: null };
  assert.equal(linkState(link, NOW), "ok");
  assert.equal(linkState(link, new Date(NOW.getTime() + 3 * 86_400_000)), "expired");
  assert.equal(linkState({ ...link, revoked_at: NOW.toISOString() }, NOW), "revoked");
  assert.equal(linkState(null, NOW), "unknown");
  assert.equal(linkState({ ...link, kind: "board", expires_at: null }, new Date(2030, 0, 1)), "ok");
  assert.equal(guestExpiry(NOW, 100), guestExpiry(NOW, 14), "a guest link never lasts more than 14 days");
});

test("a guest sees the problem and comments, not owners or followers; restricted tickets cannot be shared", () => {
  const t = mk({ description: "Drive trips", note: "Looks like the cable" });
  const v = guestView(t);
  assert.equal(v.comments.length, 1);
  assert.ok(!("owner" in v) && !("followers" in v));
  assert.equal(canShareWithGuest(mk({ restricted: true })), false);
});

test("tokens are 36 hex characters; a machine's open items are the QR page's list", () => {
  assert.match(newToken((k) => new Uint8Array(k).fill(171)), /^(ab){18}$/);
  const items = machineOpenItems([mk({ priority: "low" }), mk({ priority: "urgent" }), mk({ machine_id: "other" })], "mach-filler");
  assert.equal(items.length, 2);
  assert.equal(items[0].priority, "urgent");
});

test("a CMMS ticket number is kept as a reference only", () => {
  assert.equal(cmmsRef(" WO-10442 "), "WO-10442");
  assert.equal(cmmsRef("<script>"), null);
  assert.equal(cmmsRef(""), null);
});
