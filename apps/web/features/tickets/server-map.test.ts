import assert from "node:assert/strict";
import { test } from "node:test";
import { applyBulk } from "./logic";
import {
  callsFor, loadOrder, mergeList, mergeRows, newTicketBody, routingFromApi, shouldRetry, ticketFromApi, uploadIdFor, withUploadRetry, type ApiTicket,
} from "./server-map";
import type { Person } from "./types";

const me: Person = { id: "u-me", name: "Mia" };
const row = (over: Partial<ApiTicket> = {}): ApiTicket => ({
  id: "t1", plant_id: "p1", number: 1042, code: "#1042", title: "Capper torque fault", description: "d", kind: "work_order", status: "todo", priority: "high",
  owner: { user_id: "u-boss", name: "Boss" }, assignees: [{ user_id: "u-wes", name: "Wes" }], team: "Controls", labels: ["pm"], line_id: "l1", machine_id: "m1",
  due_on: "2026-12-20", restricted: false, wait_reason: null, close_reason: null, duplicate_of: null, source: { kind: "stop", id: "s1", label: "Stop 7", href: "/stops/s1" },
  fault_code: "F-401", stop_minutes: 12, cause: null, cause_source: null, parts_note: "", project_id: null, created_by_name: "Boss",
  created_at: "2026-12-14T09:00:00Z", updated_at: "2026-12-14T09:05:00Z", comment_count: 1, attachment_count: 1, ...over,
});

test("an API ticket becomes the screen's ticket, with names filled from ids", () => {
  const t = ticketFromApi(row(), { machine: (id) => (id === "m1" ? "Capper" : null), line: () => "Line 1" });
  assert.equal(t.number, "#1042");
  assert.deepEqual(t.owner, { id: "u-boss", name: "Boss" });
  assert.deepEqual(t.assignee, { id: "u-wes", name: "Wes" });
  assert.equal(t.machine_name, "Capper");
  assert.equal(t.line_name, "Line 1");
  assert.equal(t.source.href, "/stops/s1");
  assert.deepEqual(t.activity, []);
});

test("the timeline keeps who did it, so own-comment rights work per person", () => {
  const t = ticketFromApi(row({
    events: [{ id: "e1", kind: "comment", text: "Comment", body: "Checked it", by_name: "Mia", by_id: "u-me", at: "2026-12-14T09:10:00Z", edited_at: null, struck_at: null, attachment_ids: ["a1"] },
             { id: "e2", kind: "system", text: "Not accepted in 30 minutes", body: null, by_name: "Racklore", by_id: null, at: "2026-12-14T09:40:00Z", edited_at: null, struck_at: null, attachment_ids: [] }],
    attachments: [{ id: "a1", event_id: "e1", name: "oil.png", mime: "image/png", size_bytes: 1000, sample: false, has_preview: true, created_by_name: "Mia", created_at: "2026-12-14T09:10:00Z" }],
  }));
  assert.deepEqual(t.activity[0].by, { id: "u-me", name: "Mia" });
  assert.equal(t.activity[0].type, "comment");
  assert.deepEqual(t.activity[0].attachment_ids, ["a1"]);
  assert.equal(t.activity[1].type, "system");
  assert.equal(t.attachments[0].remote, true);
  assert.equal(t.attachments[0].preview, null); // never kept: asked for through a short-lived link
});

test("routing stored on the server reads back as people and a reason", () => {
  const r = routingFromApi({ team_id: "tm1", team_name: "Controls", reason: "Controls · Lena (lead)", routed_at: "2026-12-14T09:00:00+00:00", offered_at: "2026-12-14T09:00:00+00:00",
    origin: ["u-lena", "Lena"], target: ["u-boss", "Boss"], target_role: "lead", escalation_level: 1,
    escalations: [{ level: 1, at: "2026-12-14T09:31:00+00:00", to: ["u-boss", "Boss"], role: "line_owner" }] });
  assert.equal(r?.reason, "Controls · Lena (lead)");
  assert.deepEqual(r?.target, { id: "u-boss", name: "Boss" });
  assert.equal(r?.escalations[0].role, "line_owner");
  assert.equal(routingFromApi(null), null);
  assert.equal(routingFromApi({}), null);
});

test("a list row keeps the timeline already loaded, also when the row is newer", () => {
  const detailed = { ...ticketFromApi(row()), activity: [{ id: "e1", at: "x", by: me, text: "Comment", type: "comment" as const, note: "hi" }] };
  assert.equal(mergeList(detailed, ticketFromApi(row())).activity.length, 1);
  assert.equal(mergeList(detailed, ticketFromApi(row({ updated_at: "2026-12-14T10:00:00Z" }))).activity.length, 1);
  assert.equal(mergeList(undefined, ticketFromApi(row())).activity.length, 0);
});

test("an answer that started before a newer one is stale, per ticket", () => {
  const order = loadOrder();
  const slow = order.start(), fast = order.start();
  assert.equal(order.apply("t1", fast), true);
  assert.equal(order.apply("t1", slow), false); // the slow GET lands last and is ignored
  assert.equal(order.apply("t2", slow), true);
  assert.equal(order.apply("t1", order.start()), true);
});

test("a list answer never wipes a ticket loaded, changed or made while it was on its way", () => {
  const order = loadOrder();
  const list = order.start();
  const changed = (id: string) => order.newer(id, list);
  const entry = { id: "e1", at: "x", by: me, text: "Comment", type: "comment" as const, note: "hi" };
  const onScreen = [{ ...ticketFromApi(row({ id: "new" })) }, { ...ticketFromApi(row()), activity: [entry] }];
  order.apply("new", order.start());
  order.apply("t1", order.start());
  const stale = ticketFromApi(row({ title: "old title", updated_at: "2026-12-14T08:00:00Z" }));
  const out = mergeRows(onScreen, [stale, ticketFromApi(row({ id: "t2" }))], changed);
  assert.deepEqual(out.map((t) => t.id), ["new", "t1", "t2"]);
  assert.equal(out[1], onScreen[1]);
  // a list asked for after those changes does update the row, and keeps the timeline
  const later = order.start();
  const next = mergeRows(onScreen, [ticketFromApi(row({ title: "renamed" }))], (id) => order.newer(id, later));
  assert.deepEqual(next.map((t) => [t.title, t.activity.length]), [["renamed", 1]]);
});

test("each change becomes the API call that makes it real", () => {
  const t = { id: "t 1" };
  const one = (c: Parameters<typeof callsFor>[0], ids: string[] = []) => callsFor(c, t, me, ids);
  assert.deepEqual(one({ kind: "owner", to: { id: "u-wes", name: "Wes" } })[0], { method: "PUT", path: "/tickets/t%201/owner", body: { your_name: "Mia", owner: { user_id: "u-wes", name: "Wes" } } });
  assert.deepEqual(one({ kind: "assign", to: null })[0].body, { your_name: "Mia", assignees: [] });
  assert.deepEqual(one({ kind: "status", to: "waiting", wait_reason: "parts" })[0].body, { your_name: "Mia", status: "waiting", wait_reason: "parts", close_reason: null, duplicate_of: null });
  assert.deepEqual(one({ kind: "status", to: "done" })[0].body, { your_name: "Mia", status: "done", wait_reason: null, close_reason: "fixed", duplicate_of: null });
  assert.equal((one({ kind: "status", to: "open" })[0].body as { status: string }).status, "new"); // an old status name is today's
  assert.deepEqual(one({ kind: "due", to: null })[0].body, { your_name: "Mia", clear_due: true });
  assert.deepEqual(one({ kind: "due", to: "2026-12-30" })[0].body, { your_name: "Mia", due_on: "2026-12-30" });
  assert.deepEqual(one({ kind: "parts", to: "2 belts" })[0].body, { your_name: "Mia", parts_note: "2 belts" });
  assert.deepEqual(one({ kind: "follow", on: false })[0], { method: "PUT", path: "/tickets/t%201/following", body: { your_name: "Mia", follow: false } });
  assert.deepEqual(one({ kind: "unlink", id: "l1" })[0], { method: "DELETE", path: "/tickets/t%201/links/l1", query: { your_name: "Mia" } });
  assert.deepEqual(one({ kind: "comment", text: " Looks good ", people: [{ id: "u-wes", name: "Wes" }] }, ["a9"])[0].body,
    { your_name: "Mia", text: "Looks good", attachment_ids: ["a9"], people: [{ user_id: "u-wes", name: "Wes" }] });
  assert.deepEqual(one({ kind: "comment", text: "  " }), []);               // nothing to say, nothing sent
  assert.deepEqual(one({ kind: "comment", text: "", attachments: [] }, ["a9"]).length, 1); // a photo alone is a comment
  assert.deepEqual(one({ kind: "attach", attachments: [] }), []);             // files go up one by one, not as JSON
});

test("a new ticket is sent for the server to route", () => {
  const b = newTicketBody({ title: " Capper down ", owner: null, kind: "controls_check", cause: "Worn belt", cause_source: "WO 12" }, me);
  assert.equal(b.title, "Capper down");
  assert.deepEqual(b.owner, { user_id: "u-me", name: "Mia" }); // the caller when nobody was picked
  assert.equal(b.auto_route, true);
  assert.equal(b.cause_source, "WO 12");
  assert.equal(newTicketBody({ title: "x", owner: me, cause: null, cause_source: "ignored" }, me).cause_source, null); // a source only travels with a cause
});

test("an upload id is made once per file and fits the server's limits", () => {
  const id = uploadIdFor({ id: "11111111-2222-3333-4444-555555555555" });
  assert.equal(id, uploadIdFor({ id: "11111111-2222-3333-4444-555555555555" }));
  assert.ok(id.length >= 8 && id.length <= 80);
  assert.ok(uploadIdFor({ id: "a" }).length >= 8);
});

test("a dropped connection is sent again; a refusal is not", async () => {
  assert.equal(shouldRetry(0, "CLIENT_NETWORK"), true);
  assert.equal(shouldRetry(0, "CLIENT_TIMEOUT"), true);
  assert.equal(shouldRetry(503, "HTTP_503"), true);
  assert.equal(shouldRetry(422, "STORE_INVALID_INPUT"), false);
  assert.equal(shouldRetry(404, "STORE_NOT_FOUND"), false);
  assert.equal(shouldRetry(0, "CLIENT_NOT_CONFIGURED"), false);
  const waits: number[] = [];
  let tries = 0;
  const got = await withUploadRetry(async () => { if (++tries < 3) throw Object.assign(new Error("net"), { status: 0, code: "CLIENT_NETWORK" }); return "stored"; }, async (ms) => { waits.push(ms); }, [10, 20, 30]);
  assert.equal(got, "stored");
  assert.deepEqual(waits, [10, 20]);
  // gives up after the last delay
  tries = 0;
  await assert.rejects(withUploadRetry(async () => { tries++; throw Object.assign(new Error("net"), { status: 0, code: "CLIENT_NETWORK" }); }, async () => {}, [1, 1]));
  assert.equal(tries, 3);
  // a refusal stops at once
  tries = 0;
  await assert.rejects(withUploadRetry(async () => { tries++; throw Object.assign(new Error("big"), { status: 422, code: "STORE_INVALID_INPUT" }); }, async () => {}, [1, 1]));
  assert.equal(tries, 1);
});

test("the screen's rule check agrees with what the server will say, before anything is sent", () => {
  const t = ticketFromApi(row({ status: "in_progress" }));
  const res = applyBulk([t], new Set(["t1"]), { kind: "status", to: "waiting" }, me, "2026-12-14T10:00:00Z", () => "x");
  assert.equal(res.skipped.length, 1);                    // waiting needs a reason: never reaches the API
  assert.equal(res.tickets[0].status, "in_progress");
});
