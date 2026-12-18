import { test } from "node:test";
import assert from "node:assert/strict";
import { canScreenshot, isShortcut, MAX_TEXT, MASK_SELECTOR, oneLine, replyLine, statusTone, unreadReplies, validateText } from "./logic";
import { PAPERCUT_COLUMNS } from "./columns";
import type { Papercut } from "./types";

const cut = (o: Partial<Papercut> = {}): Papercut => ({
  id: "1", text: "Saving a fix takes four clicks", page: "/tickets", role: "Controls", has_screenshot: false, status: "new",
  reply: null, replied_at: null, reply_seen: false, created_at: "2026-12-18T09:00:00Z", mine: true, ...o,
});
const key = (k: string, o = {}) => ({ key: k, code: "Slash", shiftKey: true, altKey: true, ctrlKey: false, metaKey: false, ...o });

test("one line of text, 1 to 500 characters", () => {
  assert.equal(validateText("Too many clicks"), null);
  assert.match(validateText("   \n ")!, /one line/);
  assert.match(validateText("x".repeat(MAX_TEXT + 1))!, /500/);
  assert.equal(oneLine(" a \n  b\t c "), "a b c");
});

test("Alt+Shift+? opens it, but never while typing, in a dialog, or with Ctrl or Meta; a bare ? stays with Help", () => {
  assert.equal(isShortcut(key("?"), false, false), true);
  assert.equal(isShortcut(key("?"), true, false), false);
  assert.equal(isShortcut(key("?"), false, true), false);
  assert.equal(isShortcut(key("?", { ctrlKey: true }), false, false), false);
  assert.equal(isShortcut(key("?", { altKey: false }), false, false), false, "the help panel owns the bare ? key");
  assert.equal(isShortcut(key("a", { code: "KeyA" }), false, false), false);
  assert.equal(isShortcut(key("?", { repeat: true }), false, false), false);
});

test("no screenshot on a customer-data page, but similar names are fine", () => {
  assert.equal(canScreenshot("/customer-data"), false);
  assert.equal(canScreenshot("/customer-data/acme"), false);
  assert.equal(canScreenshot("/customer-datasheets"), true);
  assert.equal(canScreenshot("/tickets"), true);
});

test("inputs and anything marked private are masked", () => {
  for (const s of ["input", "textarea", "select", "[data-private]", "[contenteditable='true']"]) assert.ok(MASK_SELECTOR.includes(s));
});

test("replies: unread count, inbox line, tones", () => {
  const list = [cut(), cut({ reply: "Fixed in 2.4", reply_seen: false }), cut({ reply: "ok", reply_seen: true })];
  assert.equal(unreadReplies(list), 1);
  assert.equal(replyLine(cut({ reply: "Fixed in 2.4" })), "Re: “Saving a fix takes four clicks” — Fixed in 2.4");
  assert.match(replyLine(cut({ text: "x".repeat(100), reply: "Yes" })), /^Re: “x{57}…” — Yes$/);
  assert.equal(replyLine(cut({ status: "planned" })), "Re: “Saving a fix takes four clicks” — Planned");
  assert.equal(statusTone("fixed"), "success");
});

test("the table's columns give plain values for sort, filter and CSV", () => {
  const p = cut({ status: "wont_fix", reply: "Out of scope" });
  const v = Object.fromEntries(PAPERCUT_COLUMNS.map((c) => [c.id, c.value(p)]));
  assert.deepEqual([v.status, v.page, v.role, v.reply], ["Won't fix", "/tickets", "Controls", "Out of scope"]);
  assert.ok(PAPERCUT_COLUMNS.find((c) => c.id === "actions")!.noExport);
});

test("each unread reply is one inbox entry, newest first, opening the papercuts page", async () => {
  const { replyEntries } = await import("./logic");
  const list = [cut({ id: "a", reply: "One", replied_at: "2026-12-16T10:00:00Z" }), cut({ id: "b", reply: "Two", replied_at: "2026-12-17T10:00:00Z" }), cut({ id: "c", reply: "Seen", reply_seen: true }), cut({ id: "d" })];
  assert.deepEqual(replyEntries(list).map((e) => [e.id, e.href]), [["papercut:b", "/me/scorecard/papercuts"], ["papercut:a", "/me/scorecard/papercuts"]]);
});
