import { test } from "node:test";
import assert from "node:assert/strict";
import { parseMarkdown, parseInline, safeHref } from "./markdown";

test("headings, paragraphs and lists become blocks", () => {
  const b = parseMarkdown("# Plan\n\nSwap the module.\nKeep the rack.\n\n- one\n- two\n\n1. first\n2. second");
  assert.deepEqual(b.map((x) => x.type), ["heading", "para", "list", "list"]);
  assert.equal(b[0].type === "heading" && b[0].level, 1);
  assert.equal(b[2].type === "list" && b[2].ordered, false);
  assert.equal(b[3].type === "list" && b[3].items.length, 2);
  assert.equal(b[3].type === "list" && b[3].ordered, true);
});

test("raw HTML stays plain text, never markup", () => {
  const b = parseMarkdown("<script>alert(1)</script> <img src=x onerror=y>");
  assert.equal(b.length, 1);
  const inl = b[0].type === "para" ? b[0].inline : [];
  assert.deepEqual(inl, [{ type: "text", text: "<script>alert(1)</script> <img src=x onerror=y>" }]);
});

test("bold and code spans", () => {
  assert.deepEqual(parseInline("a **b** `c`", new Set()), [
    { type: "text", text: "a " }, { type: "bold", text: "b" }, { type: "text", text: " " }, { type: "code", text: "c" },
  ]);
});

test("only http(s) links survive", () => {
  assert.equal(safeHref("https://example.com/x"), "https://example.com/x");
  assert.equal(safeHref("javascript:alert(1)"), null);
  assert.equal(safeHref("data:text/html,hi"), null);
  assert.deepEqual(parseInline("[ok](https://a.b/c) [bad](javascript:x)", new Set()), [
    { type: "link", text: "ok", href: "https://a.b/c" }, { type: "text", text: " " }, { type: "text", text: "bad" },
  ]);
});

test("known rule ids become citation refs", () => {
  const inl = parseInline("Blocked by R-CAT-001 and R-X.", new Set(["R-CAT-001"]));
  assert.deepEqual(inl, [
    { type: "text", text: "Blocked by " }, { type: "rule", id: "R-CAT-001" }, { type: "text", text: " and R-X." },
  ]);
});
