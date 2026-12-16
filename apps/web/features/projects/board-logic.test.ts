import assert from "node:assert/strict";
import test from "node:test";
import {
  addDays, boardProblem, defaultBoard, diffDays, dragDays, filterRows, groupRows, isOverdueRow, matchesRow, moveItem, nextMilestone,
  parseAdd, parseCustom, progress, progressText, riskReasons, shiftDates, sortRows, statusKey, sums, timelineLayout, toRow, toRows, weekStart, wipText,
} from "./board-logic";
import { NO_FILTERS, type Item, type Row } from "./board-types";
import { buildFromTemplate, TEMPLATE_KEYS, TEMPLATES } from "./templates";
import { seedTickets } from "../tickets/seed";

const board = defaultBoard();
let n = 0;
const item = (o: Partial<Item> = {}): Item => ({
  id: `i${++n}`, project_id: "p1", ticket_id: null, title: `Item ${n}`, status: "todo", owner_name: null, assignee_name: null, team: "", kind: "task",
  priority: "normal", line_id: null, machine_id: null, start_on: null, due_on: null, milestone_id: null, estimate_h: null, cost: null, custom: {},
  position: n, ...o,
});
const row = (o: Partial<Item> = {}): Row => toRow(item(o), null, board);
const ME = { id: "me", name: "Me" };
const TODAY = "2026-12-08";

test("status keys come from the label and never collide", () => {
  assert.equal(statusKey("In progress", []), "in_progress");
  assert.equal(statusKey("In progress", ["in_progress"]), "in_progress_2");
  assert.equal(statusKey("???", []), "status");
});

test("board config problems are named", () => {
  assert.equal(boardProblem(defaultBoard()), null);
  const b = defaultBoard();
  assert.match(boardProblem({ ...b, statuses: [] })!, /1 to 12/);
  assert.match(boardProblem({ ...b, statuses: b.statuses.map((s) => ({ ...s, done: false })) })!, /finished/);
  assert.match(boardProblem({ ...b, statuses: [b.statuses[0], b.statuses[0], b.statuses[2]] })!, /same key/);
  assert.match(boardProblem({ ...b, statuses: b.statuses.map((s) => ({ ...s, wip: 0 })) })!, /WIP/);
  assert.match(boardProblem({ ...b, fields: [{ id: "x", name: "X", type: "select", options: [] }] })!, /options/);
});

test("a ticket item reads the ticket live; a draft keeps its own words", () => {
  const t = seedTickets(new Date("2026-12-08T09:00:00Z"))[0];
  const r = toRow(item({ ticket_id: t.id, title: "stale", status: "doing", due_on: null }), t, board);
  assert.equal(r.title, t.title);
  assert.equal(r.number, t.number);
  assert.equal(r.owner, t.owner.name);
  assert.equal(r.due_on, t.due_on);                       // the ticket's due date until the project sets its own
  assert.equal(toRow(item({ ticket_id: t.id, due_on: "2027-01-01" }), t, board).due_on, "2027-01-01");
  const d = row({ title: "Order servo", owner_name: "Erin" });
  assert.equal(d.number, null);
  assert.equal(d.owner, "Erin");
  assert.equal(toRows([item({ ticket_id: t.id })], [t], board)[0].title, t.title);
  assert.equal(toRows([item({ ticket_id: "gone" })], [t], board)[0].title, `Item ${n}`);   // a ticket the viewer cannot open: the item's own title
});

test("filters match the ticket list's: status, owner, team, priority, overdue, mine, number", () => {
  const rows = [
    row({ title: "A", status: "doing", owner_name: "Erin", team: "Maintenance", priority: "high", due_on: "2026-12-01" }),
    row({ title: "B", status: "done", owner_name: "Me", due_on: "2026-12-01" }),
    row({ title: "C", team: "Controls", due_on: "2027-01-01" }),
  ];
  const f = (o: Partial<typeof NO_FILTERS>) => filterRows(rows, { ...NO_FILTERS, ...o }, TODAY, ME).map((r) => r.title);
  assert.deepEqual(f({}), ["A", "B", "C"]);
  assert.deepEqual(f({ status: "doing" }), ["A"]);
  assert.deepEqual(f({ team: "Controls" }), ["C"]);
  assert.deepEqual(f({ priority: "high" }), ["A"]);
  assert.deepEqual(f({ overdue: true }), ["A"]);                       // B is done, so not overdue
  assert.deepEqual(f({ mine: true }), ["B"]);
  assert.deepEqual(f({ q: "controls" }), ["C"]);
  assert.equal(isOverdueRow(rows[1], TODAY), false);
  assert.equal(matchesRow(rows[0], { ...NO_FILTERS, q: "erin maintenance" }, TODAY, ME), true);
});

test("sort: manual order, due date with undated last, priority, status order", () => {
  const rows = [row({ title: "late", due_on: "2027-02-01", position: 3, priority: "low" }), row({ title: "none", position: 1, status: "done" }),
    row({ title: "soon", due_on: "2026-12-20", position: 2, priority: "urgent", status: "doing" })];
  const by = (k: Parameters<typeof sortRows>[1]) => sortRows(rows, k, board).map((r) => r.title);
  assert.deepEqual(by("manual"), ["none", "soon", "late"]);
  assert.deepEqual(by("due"), ["soon", "late", "none"]);
  assert.deepEqual(by("priority"), ["soon", "none", "late"]);
  assert.deepEqual(by("status"), ["late", "soon", "none"]);
  assert.deepEqual(by("title"), ["late", "none", "soon"]);
});

test("status columns keep the board's order and count WIP; other groupings put 'none' last", () => {
  const b = { statuses: [{ key: "todo", label: "To do", wip: null, done: false }, { key: "doing", label: "Doing", wip: 1, done: false }, { key: "done", label: "Done", wip: null, done: true }] };
  const rows = [row({ status: "doing", team: "Z" }), row({ status: "doing" }), row({ status: "todo", team: "A" })].map((r, i) => ({ ...r, status: ["doing", "doing", "todo"][i] }));
  const cols = groupRows(rows, "status", b);
  assert.deepEqual(cols.map((c) => c.key), ["todo", "doing", "done"]);
  assert.equal(cols[2].rows.length, 0);                                // an empty column still exists: a drop target
  assert.equal(cols[1].over, true);
  assert.equal(wipText(cols[1]), "2 of 1, over the limit");
  assert.equal(wipText(cols[0]), "1");
  const teams = groupRows(rows, "team", b);
  assert.deepEqual(teams.map((g) => g.label), ["A", "Z", "No team"]);
  assert.equal(groupRows(rows, "", b).length, 1);
});

test("dragging a card: into a column, ahead of another card, to the end, onto itself", () => {
  const items = [item({ id: "a", status: "todo", position: 1 }), item({ id: "b", status: "todo", position: 2 }), item({ id: "c", status: "doing", position: 1 })];
  const order = (l: Item[], s: string) => l.filter((i) => i.status === s).sort((x, y) => x.position - y.position).map((i) => i.id);
  assert.deepEqual(order(moveItem(items, "a", "doing"), "doing"), ["c", "a"]);
  assert.deepEqual(order(moveItem(items, "a", "doing", "c"), "doing"), ["a", "c"]);
  assert.deepEqual(order(moveItem(items, "b", "todo", "a"), "todo"), ["b", "a"]);
  assert.deepEqual(order(moveItem(moveItem(items, "b", "todo", "a"), "a", "todo", "b"), "todo"), ["a", "b"]);
  assert.equal(moveItem(items, "a", "doing", "a"), items);
  assert.equal(moveItem(items, "zzz", "doing"), items);
  assert.equal(moveItem(items, "a", "doing", "b"), items);               // "b" is not in that column
  assert.equal(items[0].status, "todo");                                 // the input list is not changed
});

test("progress counts done in the board's finished statuses; overdue only counts open items", () => {
  const rows = [row({ status: "done", due_on: "2026-12-01" }), row({ status: "todo", due_on: "2026-12-01" }), row({ status: "doing" }), row({ status: "todo", due_on: "2027-01-01" })];
  const p = progress(rows, TODAY);
  assert.deepEqual(p, { total: 4, done: 1, open: 3, overdue: 1, pct: 25 });
  assert.equal(progressText(p), "1 of 4 done, 1 overdue");
  assert.equal(progressText(progress([], TODAY)), "No items yet");
  assert.equal(progress([], TODAY).pct, 0);
});

test("sums add what people typed and nothing else", () => {
  assert.deepEqual(sums([row({ estimate_h: 1.25, cost: 100.1 }), row({ estimate_h: 2, cost: 200.2 }), row()]), { estimate_h: 3.25, cost: 300.3 });
  assert.deepEqual(sums([]), { estimate_h: 0, cost: 0 });
});

test("next milestone is the earliest open one from today; risk names its reasons", () => {
  const ms = [{ id: "1", title: "old", due_date: "2026-12-01", done_on: null }, { id: "2", title: "b", due_date: "2027-01-10", done_on: null },
    { id: "3", title: "a", due_date: "2026-12-20", done_on: null }, { id: "4", title: "x", due_date: "2026-12-09", done_on: "2026-12-08" }];
  assert.equal(nextMilestone(ms, TODAY)?.title, "a");
  assert.equal(nextMilestone([], TODAY), null);
  const posts = [{ id: "p", health: "at_risk" as const, note: "", author_name: "E", created_at: "2026-12-07T10:00:00Z" },
    { id: "q", health: "on_track" as const, note: "", author_name: "E", created_at: "2026-11-01T10:00:00Z" }];
  const prog = { total: 3, done: 0, open: 3, overdue: 2, pct: 0 };
  assert.deepEqual(riskReasons({ posts, progress: prog, milestones: ms, today: TODAY, open: true }), ["Owner says at risk", "2 overdue items", "1 milestone past due"]);
  assert.deepEqual(riskReasons({ posts: [], progress: { ...prog, overdue: 0 }, milestones: [], today: TODAY, open: true }), []);
  assert.deepEqual(riskReasons({ posts, progress: prog, milestones: ms, today: TODAY, open: false }), []);   // a finished project is not at risk
});

test("custom field text is checked against the field type", () => {
  const f = (type: "text" | "number" | "select" | "date" | "cost", options: string[] = []) => ({ id: "x", name: "X", type, options });
  assert.equal(parseCustom(f("number"), "1,200"), 1200);
  assert.equal(parseCustom(f("cost"), "$50"), 50);
  assert.equal(parseCustom(f("number"), "-1"), undefined);
  assert.equal(parseCustom(f("number"), "abc"), undefined);
  assert.equal(parseCustom(f("date"), "2027-02-30x"), undefined);
  assert.equal(parseCustom(f("date"), "2027-02-03"), "2027-02-03");
  assert.equal(parseCustom(f("select", ["S", "L"]), "XL"), undefined);
  assert.equal(parseCustom(f("select", ["S", "L"]), "L"), "L");
  assert.equal(parseCustom(f("text"), "  "), null);
});

test("date helpers", () => {
  assert.equal(addDays("2026-12-30", 3), "2027-01-02");
  assert.equal(diffDays("2026-12-01", "2026-12-08"), 7);
  assert.equal(weekStart("2026-12-08"), "2026-12-07");     // a Tuesday -> Monday
  assert.equal(weekStart("2026-12-07"), "2026-12-07");
  assert.equal(weekStart("2026-12-13"), "2026-12-07");     // Sunday belongs to the week before
});

test("timeline: bars, markers, today line, shaded windows and unscheduled items", () => {
  const rows = [row({ title: "a", start_on: "2026-12-07", due_on: "2026-12-13" }), row({ title: "b", due_on: "2026-12-20" }), row({ title: "c" }),
    row({ title: "d", start_on: "2026-12-14", due_on: "2026-12-14", status: "done" })];
  const t = timelineLayout(rows, [{ id: "m", title: "Restart", due_date: "2026-12-25", done_on: null }], [{ start: "2026-12-14", end: "2026-12-16", label: "Shutdown" }], "week", "2026-12-10");
  assert.equal(t.lo, "2026-12-07");
  assert.equal(t.hi, "2026-12-28");
  assert.equal(t.days, 21);
  assert.deepEqual(t.unscheduled.map((r) => r.title), ["c"]);
  assert.equal(t.bars.length, 3);
  const [a, b] = t.bars;
  assert.equal(a.left, 0);
  assert.ok(Math.abs(a.width - (7 / 21) * 100) < 1e-9);          // 7 days inclusive of both ends
  assert.ok(Math.abs(b.left - (13 / 21) * 100) < 1e-9);          // one date only: a one-day bar on that day
  assert.ok(b.width < 5);
  assert.equal(t.bars[2].done, true);
  assert.ok(Math.abs(t.today! - (3 / 21) * 100) < 1e-9);
  assert.ok(Math.abs(t.markers[0].at - (18 / 21) * 100) < 1e-9);
  assert.equal(t.markers[0].overdue, false);
  assert.ok(Math.abs(t.windows[0].left - (7 / 21) * 100) < 1e-9);
  assert.ok(Math.abs(t.windows[0].width - (3 / 21) * 100) < 1e-9);
  assert.deepEqual(t.ticks.map((x) => x.label), ["12-07", "12-14", "12-21"]);
  const m = timelineLayout(rows, [], [], "month", "2026-12-10");
  assert.equal(m.lo, "2026-12-01");
  assert.equal(m.hi, "2027-01-01");
  assert.deepEqual(m.ticks.map((x) => x.label), ["2026-12"]);
  const empty = timelineLayout([], [], [], "week", TODAY);
  assert.equal(empty.bars.length, 0);
  assert.ok(empty.today !== null);
});

test("an item whose due date is before its start still draws, start to due swapped", () => {
  const t = timelineLayout([row({ start_on: "2026-12-10", due_on: "2026-12-08" })], [], [], "week", TODAY);
  assert.ok(t.bars[0].width > 0);
});

test("dragging a bar shifts both dates by whole days; a drag in pixels becomes days", () => {
  assert.deepEqual(shiftDates({ start_on: "2026-12-07", due_on: "2026-12-09" }, 3), { start_on: "2026-12-10", due_on: "2026-12-12" });
  assert.deepEqual(shiftDates({ start_on: null, due_on: "2026-12-09" }, -2), { start_on: null, due_on: "2026-12-07" });
  assert.equal(dragDays(100, 700, 21), 3);
  assert.equal(dragDays(-40, 700, 21), -1);
  assert.equal(dragDays(5, 700, 21), 0);
  assert.equal(dragDays(5, 0, 21), 0);
});

test("add-item input: a title is a draft, # asks for a ticket", () => {
  assert.deepEqual(parseAdd("  Order servo "), { kind: "draft", title: "Order servo" });
  assert.deepEqual(parseAdd("#1042"), { kind: "ticket", query: "1042" });
  assert.deepEqual(parseAdd("# crane"), { kind: "ticket", query: "crane" });
  assert.deepEqual(parseAdd("   "), { kind: "none" });
  assert.equal((parseAdd("x".repeat(300)) as { title: string }).title.length, 200);
});

test("every template builds a valid board; dates follow the project's dates", () => {
  for (const k of TEMPLATE_KEYS) {
    const s = buildFromTemplate(k, "2027-01-04", "2027-01-10");
    assert.equal(boardProblem({ ...s.config, line_ids: [] }), null, k);
    const keys = new Set(s.config.statuses.map((x) => x.key));
    assert.ok(s.items.every((i) => keys.has(i.status)), `${k}: starter items sit in real statuses`);
    assert.ok(s.items.every((i) => !i.start_on || !i.due_on || i.start_on <= i.due_on), `${k}: no item ends before it starts`);
    assert.ok(TEMPLATES[k].name.length > 0);
  }
  assert.equal(TEMPLATE_KEYS.length, 13);
});

test("planned shutdown: plant-wide, shaded window, prep before the stop, restart on the due date", () => {
  const s = buildFromTemplate("shutdown", "2027-01-04", "2027-01-10");
  assert.equal(s.config.scope, "plant");
  assert.deepEqual(s.config.windows, [{ start: "2027-01-04", end: "2027-01-10", label: "Shutdown window" }]);
  assert.ok(s.items.some((i) => i.due_on && i.due_on < "2027-01-04"), "prep items come before the window");
  assert.deepEqual(s.milestones, [{ title: "Shutdown starts", due_date: "2027-01-04" }, { title: "Restart", due_date: "2027-01-10" }]);
  assert.equal(s.project_kind, "retrofit");
});

test("quality CAPA has the eight steps; new line install carries the line setup steps; blank has none", () => {
  const capa = buildFromTemplate("capa", "2027-01-04", null);
  assert.deepEqual(capa.items.map((i) => i.title.slice(0, 2)), ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]);
  assert.equal(capa.items.find((i) => i.title.startsWith("D3"))?.priority, "urgent");
  const install = buildFromTemplate("install", "2027-01-04", "2027-03-01");
  assert.ok(install.items.filter((i) => i.title.startsWith("Line setup: ")).length >= 5);
  const blank = buildFromTemplate("blank", null, null);
  assert.deepEqual([blank.items.length, blank.milestones.length, blank.config.statuses.length], [0, 0, 3]);
});

test("without dates a template still creates items, just undated", () => {
  const s = buildFromTemplate("kaizen", null, null);
  assert.ok(s.items.length > 0);
  assert.ok(s.items.every((i) => i.start_on === null && i.due_on === null));
  assert.deepEqual(s.milestones, []);
});

test("items never run past the due date unless their offset starts after it", () => {
  const s = buildFromTemplate("changeover", "2027-01-04", "2027-01-20");
  assert.ok(s.items.filter((i) => i.start_on && i.start_on <= "2027-01-20").every((i) => i.due_on! <= "2027-01-20"));
});

test("department templates: every phase is a milestone holding its checklist, stretched to the project's dates", () => {
  for (const k of ["a3", "kaizen_event", "apqp", "eng_change", "reliability", "capa", "plc_change", "changeover_reduction"] as const) {
    const s = buildFromTemplate(k, "2027-01-04", "2027-06-30");
    const phases = new Set(s.milestones.map((m) => m.title));
    assert.ok(TEMPLATES[k].department && TEMPLATES[k].default_kpi, k);
    assert.ok(s.items.length > 0 && s.items.every((i) => i.phase && phases.has(i.phase)), k);
  }
  const apqp = buildFromTemplate("apqp", "2027-01-04", "2027-06-30");
  assert.equal(apqp.milestones.length, 5);
  assert.equal(apqp.items.filter((i) => i.title.startsWith("PPAP ")).length, 18);
  assert.equal(apqp.milestones.at(-1)!.due_date, "2027-06-30");
  assert.equal(apqp.project_kind, "npi");
});
