import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addView, applyBulk, applyChange, applyFilters, buildTicket, canSee, checkFile, checkMove, commentRights, createHref, editComment, facetCounts,
  isOverdue, MAX_FILE_BYTES, migrateOrder, myWork, nextNumber, noticesFor, openTicketsAt, parseBody, parseNumberQuery, prefillFromQuery,
  readFilters, removeComment, sortTickets, tabCounts, ticketRefsIn, ticketsToCsv, TicketError, mentionsIn,
} from "./logic";
import { NO_FILTERS, UNASSIGNED, type Attachment, type Person, type Ticket } from "./types";

const me: Person = { id: "me", name: "You" };
const maria: Person = { id: "u-maria", name: "Maria Gomez" };
const dev: Person = { id: "u-dev", name: "Dev Patel" };
const AT = "2026-12-10T09:00:00.000Z";
let n = 0;
const nid = () => `id-${++n}`;
const me1 = { id: "me" };

const make = (o: Partial<Parameters<typeof buildTicket>[0]> = {}, existing: Ticket[] = []) =>
  buildTicket({ title: "Capper torque fault", owner: maria, machine_id: "m1", machine_name: "Capper", line_id: "l1", line_name: "Filler 2", ...o }, existing, me, AT, nid);

/* ---- numbering ---- */

test("numbers start at #1001, go up by one per plant and are never reused", () => {
  assert.equal(nextNumber([]), "#1001");
  const a = make();
  const b = make({}, [a]);
  assert.deepEqual([a.number, b.number], ["#1001", "#1002"]);
  // a ticket with a gap keeps counting from the highest: #1042 -> #1043
  assert.equal(nextNumber([{ number: "#1042" }, { number: "#1007" }]), "#1043");
});

test("search by number accepts #1042, 1042 and 'ticket 1042' only", () => {
  assert.equal(parseNumberQuery("#1042"), 1042);
  assert.equal(parseNumberQuery(" 1042 "), 1042);
  assert.equal(parseNumberQuery("Ticket 1042"), 1042);
  assert.equal(parseNumberQuery("capper 1042"), null);
  assert.equal(parseNumberQuery(""), null);
});

/* ---- owner required ---- */

test("a ticket cannot be made without an owner or a title", () => {
  assert.throws(() => make({ owner: null }), (e: unknown) => e instanceof TicketError && e.code === "TICKET_OWNER_REQUIRED");
  assert.throws(() => make({ title: "   " }), (e: unknown) => e instanceof TicketError && e.code === "TICKET_TITLE_REQUIRED");
});

test("assignee can be empty or several; the owner follows and the first assignee is kept in sync", () => {
  const t = make();
  assert.deepEqual(t.assignees, []);
  assert.equal(t.status, "new");
  const two = applyChange(t, { kind: "assignees", to: [dev, me] }, me, AT, nid());
  assert.equal(two.assignees.length, 2);
  assert.equal(two.assignee?.id, "u-dev");
  assert.equal(two.status, "todo");
  assert.match(two.activity.at(-1)!.text, /Assigned to Dev Patel, You \(New → To do\)/);
  const none = applyChange(two, { kind: "assignees", to: [] }, me, AT, nid());
  assert.equal(none.status, "new");
  assert.equal(none.assignee, null);
});

test("the owner can be changed but never removed", () => {
  const t = make();
  assert.equal(applyChange(t, { kind: "owner", to: dev }, me, AT, nid()).owner.id, "u-dev");
  assert.throws(() => applyChange(t, { kind: "owner", to: null as unknown as Person }, me, AT, nid()), /needs an owner/);
});

/* ---- status rules ---- */

test("Waiting needs one reason; Done is closed as fixed unless said otherwise; a duplicate names the other ticket", () => {
  const t = make();
  assert.equal(checkMove(t, "waiting").ok, false);
  assert.equal(checkMove(t, "waiting", { wait_reason: "vendor" }).ok, true);
  assert.equal(checkMove(t, "done").ok, true);
  assert.equal(applyChange(t, { kind: "status", to: "done" }, me, AT, nid()).close_reason, "fixed");
  assert.equal(checkMove(t, "done", { close_reason: "nope" as never }).ok, false);
  assert.equal(checkMove(t, "done", { close_reason: "fixed" }).ok, true);
  const noTarget = checkMove(t, "done", { close_reason: "duplicate" });
  assert.equal(noTarget.ok === false && noTarget.code, "TICKET_DUPLICATE_TARGET_REQUIRED");
  const self = checkMove(t, "done", { close_reason: "duplicate", duplicate_of: t.id });
  assert.equal(self.ok === false && self.code, "TICKET_DUPLICATE_OF_SELF");
  assert.equal(checkMove(t, "done", { close_reason: "duplicate", duplicate_of: "other" }).ok, true);
});

test("Verified only follows Done", () => {
  const t = make();
  assert.throws(() => applyChange(t, { kind: "status", to: "verified" }, me, AT, nid()), (e: unknown) => e instanceof TicketError && e.code === "TICKET_VERIFY_NEEDS_DONE");
  const done = applyChange(t, { kind: "status", to: "done", close_reason: "fixed" }, me, AT, nid());
  const ver = applyChange(done, { kind: "status", to: "verified" }, me, AT, nid());
  assert.equal(ver.status, "verified");
  assert.equal(ver.close_reason, "fixed");
});

test("the status line ends with '→ Done' so the fix check can find when it was closed", () => {
  const done = applyChange(make(), { kind: "status", to: "done", close_reason: "fixed" }, me, AT, nid());
  assert.match(done.activity.at(-1)!.text, /→ Done$/);
  assert.equal(done.activity.at(-1)!.note, "Closed: fixed");
});

test("reopening a closed ticket clears the closed reason; waiting clears when it moves on", () => {
  const w = applyChange(make(), { kind: "status", to: "waiting", wait_reason: "parts" }, me, AT, nid());
  assert.equal(w.wait_reason, "parts");
  const dup = applyChange(w, { kind: "status", to: "done", close_reason: "duplicate", duplicate_of: "x" }, me, AT, nid());
  assert.equal(dup.wait_reason, null);
  assert.equal(dup.duplicate_of, "x");
  const re = applyChange(dup, { kind: "status", to: "in_progress" }, me, AT, nid());
  assert.deepEqual([re.close_reason, re.duplicate_of], [null, null]);
});

test("old status names are read as today's", () => {
  const w = applyChange(make(), { kind: "status", to: "waiting_parts" }, me, AT, nid());
  assert.equal(w.status, "waiting");
});

test("bulk: a ticket that breaks a rule is skipped and reported; unchanged ones get no history", () => {
  const a = make();
  const b = applyChange(make({}, [a]), { kind: "status", to: "in_progress" }, me, AT, nid());
  const res = applyBulk([a, b], new Set([a.id, b.id]), { kind: "status", to: "in_progress" }, me, AT, nid);
  assert.equal(res.tickets[1].activity.length, b.activity.length);
  assert.equal(res.tickets[0].status, "in_progress");
  const waiting = applyBulk([a, b], new Set([a.id, b.id]), { kind: "status", to: "waiting" }, me, AT, nid);
  assert.equal(waiting.skipped.length, 2);
  assert.equal(waiting.tickets[0].status, "new");
});

/* ---- visibility ---- */

test("everyone sees a ticket unless it is Restricted: then owner, assignees and admins only", () => {
  const open = make();
  assert.ok(canSee(open, { id: "anyone", admin: false }));
  const r = make({ restricted: true, assignees: [dev] });
  assert.ok(!canSee(r, { id: "anyone", admin: false }));
  assert.ok(canSee(r, { id: "u-maria", admin: false }));
  assert.ok(canSee(r, { id: "u-dev", admin: false }));
  assert.ok(canSee(r, { id: "boss", admin: true }));
});

test("machine and line lists never show a restricted ticket to someone who may not open it", () => {
  const open = make();
  const r = make({ restricted: true }, [open]);
  const viewer = { id: "tech", name: "Tech", admin: false };
  assert.deepEqual(openTicketsAt([open, r], { machineId: "m1" }, viewer).map((t) => t.id), [open.id]);
  assert.equal(openTicketsAt([open, r], { machineId: "m1" }, { ...viewer, admin: true }).length, 2);
});

/* ---- comments ---- */

const withComment = (at: string) => {
  const t = applyChange(make(), { kind: "comment", text: "Checked the clutch" }, me, at, "c1");
  return { t, c: t.activity.at(-1)! };
};

test("you can edit your own comment (shows edited) but not someone else's", () => {
  const { t } = withComment(AT);
  const later = "2026-12-10T12:00:00.000Z";
  const e = editComment(t, "c1", "Checked the clutch and belt", me, later);
  const a = e.activity.find((x) => x.id === "c1")!;
  assert.equal(a.note, "Checked the clutch and belt");
  assert.equal(a.edited_at, later);
  assert.throws(() => editComment(t, "c1", "x", maria, later), /only edit your own/);
  assert.throws(() => editComment(t, "c1", "  ", me, later), /cannot be empty/);
});

test("inside 15 minutes a comment is deleted; after that it is struck through and stays in the record", () => {
  const { t, c } = withComment(AT);
  const at = (min: number) => new Date(new Date(AT).getTime() + min * 60000);
  assert.equal(commentRights(c, me, at(14)).remove, "delete");
  assert.equal(commentRights(c, me, at(16)).remove, "strike");
  assert.equal(commentRights(c, maria, at(1)).remove, null);
  const gone = removeComment(t, "c1", me, at(10).toISOString());
  assert.ok(!gone.activity.some((x) => x.id === "c1"));
  const struck = removeComment(t, "c1", me, at(20).toISOString());
  const s = struck.activity.find((x) => x.id === "c1")!;
  assert.equal(s.note, "Checked the clutch");
  assert.ok(s.struck_at);
  assert.equal(commentRights(s, me, at(30)).edit, false);
  assert.throws(() => removeComment(t, "c1", maria, AT), /only remove your own/);
});

test("comment text: bold, lists, @mentions, #ticket links and machine links", () => {
  const ctx = { people: [maria, dev], machines: [{ id: "m1", name: "Capper" }] };
  const blocks = parseBody("**Torque** fault on Capper, ask @Maria Gomez. See #1042\n\n- first\n- second", ctx);
  assert.equal(blocks.length, 2);
  const p = blocks[0];
  assert.equal(p.t, "p");
  if (p.t !== "p") return;
  assert.deepEqual(p.inline.map((i) => i.t), ["bold", "text", "machine", "text", "mention", "text", "ticket"]);
  const list = blocks[1];
  assert.equal(list.t === "list" && list.items.length, 2);
  assert.deepEqual(ticketRefsIn("see #1042 and #1042, also #7"), ["#1042", "#7"]);
  assert.deepEqual(mentionsIn("hi @Dev Patel and @Nobody", [maria, dev]).map((x) => x.id), ["u-dev"]);
});

test("text is never read as markup: angle brackets stay plain text", () => {
  const blocks = parseBody("<script>alert(1)</script> **x**", { people: [], machines: [] });
  const p = blocks[0];
  assert.ok(p.t === "p" && p.inline[0].t === "text" && p.inline[0].text.startsWith("<script>"));
});

/* ---- following ---- */

test("owner, assignees, commenters and @mentioned people follow automatically", () => {
  let t = make({ assignees: [dev] });
  assert.deepEqual(t.followers.map((f) => f.id).sort(), ["me", "u-dev", "u-maria"]);
  t = applyChange(t, { kind: "comment", text: "ping @Maria Gomez" }, { id: "u-sam", name: "Sam" }, AT, nid(), [maria]);
  assert.ok(t.followers.some((f) => f.id === "u-sam"));
  const st = applyChange(t, { kind: "status", to: "in_progress" }, me, AT, nid());
  assert.ok(st.followers.some((f) => f.id === "me"));
});

test("a comment or status change notifies followers except the person who did it; other edits notify nobody", () => {
  const t = make({ assignees: [dev] });
  const c = { kind: "comment", text: "hello" } as const;
  const after = applyChange(t, c, me, AT, nid());
  const notes = noticesFor(t, after, c, me, AT, nid);
  assert.deepEqual(notes.map((x) => x.to).sort(), ["u-dev", "u-maria"]);
  assert.ok(notes.every((x) => !x.read && x.number === t.number));
  const p = { kind: "priority", to: "urgent" } as const;
  assert.equal(noticesFor(t, applyChange(t, p, me, AT, nid()), p, me, AT, nid).length, 0);
  const s = { kind: "status", to: "in_progress" } as const;
  assert.equal(noticesFor(t, applyChange(t, s, me, AT, nid()), s, me, AT, nid).length, 2);
});

test("unfollow removes you until you act again", () => {
  const t = applyChange(make(), { kind: "follow", on: false }, me, AT, nid());
  assert.ok(!t.followers.some((f) => f.id === "me"));
  assert.ok(applyChange(t, { kind: "follow", on: true }, me, AT, nid()).followers.some((f) => f.id === "me"));
});

/* ---- attachments ---- */

test("files over 25 MB are refused with a clear message", () => {
  assert.equal(checkFile({ name: "a.png", size: 1000 }).ok, true);
  const big = checkFile({ name: "big.pdf", size: MAX_FILE_BYTES + 1 });
  assert.equal(big.ok === false && big.code, "TICKET_FILE_TOO_LARGE");
  assert.equal(checkFile({ name: "e.txt", size: 0 }).ok, false);
});

test("a comment with a photo attaches it to the ticket and the entry", () => {
  const att: Attachment = { id: "a1", name: "jam.jpg", mime: "image/jpeg", size: 100, at: AT, by: me, preview: null, sample: false };
  const t = applyChange(make(), { kind: "comment", text: "", attachments: [att] }, me, AT, "c9");
  assert.equal(t.attachments.length, 1);
  assert.deepEqual(t.activity.at(-1)!.attachment_ids, ["a1"]);
});

/* ---- filters, lists ---- */

const list = () => {
  const a = make({ title: "Filler jam", assignees: [dev], due_on: "2026-12-01", labels: ["safety"] });
  const b = make({ title: "Label misprint", kind: "quality_hold", owner: dev, machine_id: "m2", machine_name: "Labeler", line_id: "l2", line_name: "Packaging" }, [a]);
  const c = applyChange(make({ title: "Old fix" }, [a, b]), { kind: "status", to: "done", close_reason: "fixed" }, me, AT, nid());
  return [a, b, c];
};
const TODAY = "2026-12-10";

test("filters combine; counts show what each option would give with the others applied", () => {
  const ts = list();
  assert.equal(applyFilters(ts, { ...NO_FILTERS, kind: "quality_hold" }, TODAY, me1).length, 1);
  assert.equal(applyFilters(ts, { ...NO_FILTERS, label: "safety" }, TODAY, me1).length, 1);
  assert.equal(applyFilters(ts, { ...NO_FILTERS, assignee: UNASSIGNED }, TODAY, me1).length, 2);
  assert.equal(applyFilters(ts, { ...NO_FILTERS, overdue: true }, TODAY, me1).length, 1);
  assert.equal(applyFilters(ts, { ...NO_FILTERS, owner: "u-dev" }, TODAY, me1).length, 1);
  const counts = facetCounts(ts, { ...NO_FILTERS, line: "l1" }, "kind", TODAY, me1);
  assert.equal(counts.get("work_order"), 2);
  assert.equal(counts.get("quality_hold") ?? 0, 0);
});

test("mine and following use the person looking", () => {
  const ts = list();
  assert.equal(applyFilters(ts, { ...NO_FILTERS, mine: true }, TODAY, { id: "u-dev" }).length, 2); // assigned on #1001, owner of #1002
  assert.equal(applyFilters(ts, { ...NO_FILTERS, following: true }, TODAY, { id: "nobody" }).length, 0);
});

test("search finds a number exactly and words anywhere", () => {
  const ts = list();
  assert.deepEqual(applyFilters(ts, { ...NO_FILTERS, q: "#1002" }, TODAY, me1).map((t) => t.title), ["Label misprint"]);
  assert.deepEqual(applyFilters(ts, { ...NO_FILTERS, q: "labeler misprint" }, TODAY, me1).map((t) => t.number), ["#1002"]);
  assert.equal(applyFilters(ts, { ...NO_FILTERS, q: "zzz" }, TODAY, me1).length, 0);
});

test("open and closed tabs count; done and verified are closed", () => {
  assert.deepEqual(tabCounts(list()), { open: 2, closed: 1 });
  assert.ok(!isOverdue(list()[2], TODAY));
});

test("sorting: overdue first, closed last; newest and priority options", () => {
  const ts = list();
  assert.deepEqual(sortTickets(ts, TODAY).map((t) => t.number), ["#1001", "#1002", "#1003"]);
  assert.deepEqual(sortTickets(ts, TODAY, "newest").map((t) => t.number), ["#1003", "#1002", "#1001"]);
  assert.deepEqual(sortTickets(ts, TODAY, "oldest").map((t) => t.number), ["#1001", "#1002", "#1003"]);
});

test("saved filters replace one with the same name and read back safely", () => {
  const v = addView([], "Line 1 overdue", { ...NO_FILTERS, overdue: true }, "v1");
  assert.equal(addView(v, "line 1 OVERDUE", NO_FILTERS, "v2").length, 1);
  assert.deepEqual(readFilters({ status: "nope", kind: "rework", overdue: true, q: 5 }), { ...NO_FILTERS, kind: "rework", overdue: true });
});

test("my work: open tickets assigned to me, overdue first", () => {
  const a = make({ assignees: [me], due_on: "2026-12-12" });
  const b = make({ assignees: [me], due_on: "2026-12-01" }, [a]);
  const c = applyChange(make({ assignees: [me] }, [a, b]), { kind: "status", to: "done", close_reason: "fixed" }, me, AT, nid());
  const w = myWork([a, b, c], "me", TODAY);
  assert.deepEqual(w.map((x) => [x.order.number, x.when]), [["#1002", "overdue"], ["#1001", "later"]]);
});

/* ---- older work orders ---- */

test("older work orders become 'Work order' tickets with their history and number order kept", () => {
  const old = {
    id: "o1", number: "RL-0003", title: "Gripper pad wear", machine_id: "m", machine_name: "Robot", line_id: "l", line_name: "L1", status: "assigned",
    priority: "normal", assignee: dev, due_on: null, created_at: AT, created_by: maria, updated_at: AT,
    source: { kind: "manual", id: null, label: "Created here", href: null }, fault_code: null, stop_minutes: null, cause: null, cause_source: null,
    activity: [{ id: "a", at: AT, by: maria, text: "Created" }, { id: "b", at: AT, by: maria, text: "Note", note: "Pads ordered" }],
  };
  const t = migrateOrder(old)!;
  assert.equal(t.number, "#1003");
  assert.equal(t.kind, "work_order");
  assert.equal(t.status, "todo");
  assert.equal(t.owner.id, "u-dev");
  assert.deepEqual(t.assignees.map((a) => a.id), ["u-dev"]);
  assert.equal(t.activity.length, 2);
  assert.equal(t.activity[1].type, "comment");
  assert.equal(migrateOrder(t)!.number, "#1003");
  assert.equal(migrateOrder({ nope: 1 }), null);
  assert.equal(migrateOrder({ ...old, status: "waiting_parts" })!.wait_reason, "parts");
  assert.equal(migrateOrder({ ...old, status: "done" })!.close_reason, "fixed");
});

/* ---- create from elsewhere ---- */

test("a ticket made from a stop, alarm or fix check carries what was cited and links back", () => {
  const q = new URLSearchParams(createHref({ from: "alarm", machine: "m1", fault: "E-101", cause: "Worn cable", causeSource: "Fix note", back: "/incidents/i1" }).split("?")[1]);
  const p = prefillFromQuery(q, () => "Capper");
  assert.equal(p.title, "Alarm E-101 on Capper");
  assert.equal(p.source.kind, "alarm");
  assert.equal(p.source.href, "/incidents/i1");
  assert.equal(p.cause_source, "Fix note");
  assert.equal(prefillFromQuery(new URLSearchParams("from=fix_check&machine=m1"), () => "Capper").kind, "controls_check");
  assert.equal(prefillFromQuery(new URLSearchParams("from=stop&back=//evil.example"), () => null).source.href, null);
  assert.equal(prefillFromQuery(new URLSearchParams("cause_source=nope")).cause_source, null);
  const t = make({ source: p.source, fault_code: p.fault_code });
  assert.match(t.activity[0].text, /^Created from Alarm E-101/);
});

test("CSV export neutralises spreadsheet formulas", () => {
  const csv = ticketsToCsv([make({ title: "=HYPERLINK(\"x\")" })]);
  assert.match(csv, /'=HYPERLINK/);
  assert.match(csv.split("\r\n")[0], /^number,kind,title/);
});
