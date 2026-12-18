import { test } from "node:test";
import assert from "node:assert/strict";
import type { PastFix } from "../fault-history/types";
import { detectAnswer, faultAnswer, partAnswer, type PartCard } from "./answers";
import type { SearchItem } from "./rank";

const items: SearchItem[] = [
  { kind: "fault", label: "F004", sublabel: "Cap press · Filler line 1 · Drive overtemperature", href: "/machines/mach-press/troubleshoot?code=F004", keywords: ["Drive overtemperature"] },
  { kind: "catalog", label: "1756-L83E", sublabel: "Filler PLC cell", href: "/devices/d2" },
  { kind: "catalog", label: "22F-D013N104", sublabel: "Cap press", href: "/devices/d1" },
  { kind: "machine", label: "Cap press", href: "/machines/mach-press" },
];
const fix = (n: number, extra: Partial<PastFix> = {}): PastFix => ({ id: `f${n}`, ticket_id: `t${n}`, ticket_number: 900 + n, title: "t", rule: "machine_code", why: "",
  cause: "Fan seized", fix_text: "Replaced the heatsink fan", parts: ["22-FAN1"], minutes: 45, fixed_by: "Maria Gomez", fixed_at: "2026-11-02T08:00:00.000Z", href: `/tickets/t${n}`, ...extra });

test("an exact fault code or part number asks for a card, in any spelling", () => {
  assert.deepEqual(detectAnswer("f004", items), { kind: "fault", code: "F004", meaning: "Drive overtemperature", machineId: "mach-press", machineIds: ["mach-press"] });
  assert.deepEqual(detectAnswer("F-004", items), { kind: "fault", code: "F004", meaning: "Drive overtemperature", machineId: "mach-press", machineIds: ["mach-press"] });
  assert.deepEqual(detectAnswer("1756 l83e", items), { kind: "part", catalog: "1756-L83E" });
  assert.deepEqual(detectAnswer("22f-d013n104", items), { kind: "part", catalog: "22F-D013N104" });
});

test("a code on several machines reads the fixes of each, and the book page is the first one's", () => {
  const more: SearchItem[] = [...items, { kind: "fault", label: "F004", href: "/machines/mach-wrap/troubleshoot?code=F004" }, { kind: "fault", label: "F004", href: "/machines/mach-press/troubleshoot?code=F004" }];
  assert.deepEqual(detectAnswer("F004", more), { kind: "fault", code: "F004", meaning: "Drive overtemperature", machineId: "mach-press", machineIds: ["mach-press", "mach-wrap"] });
});

test("words, half a number and unknown codes ask for nothing", () => {
  for (const q of ["cap press", "1756", "1756-L8", "F005", "ab", ""]) assert.equal(detectAnswer(q, items), null, q);
});

test("a fault card shows the last 3 fixes and the line book page", () => {
  const ask = detectAnswer("F004", items)!;
  const a = faultAnswer(ask as never, [fix(1), fix(2), fix(3), fix(4)]);
  assert.equal(a.rows.length, 4, "3 fixes and the book page");
  assert.match(a.rows[0].label, /2026-11-02 · Maria Gomez: Replaced the heatsink fan/);
  assert.equal(a.rows[0].href, "/tickets/t1");
  assert.match(a.rows[0].sublabel ?? "", /Ticket #901 · cause: Fan seized · 22-FAN1/);
  assert.equal(a.rows[3].href, "/machines/mach-press/book");
  assert.match(a.title, /F004 · Drive overtemperature/);
});

test("a fault with no written fix says so and does not invent one", () => {
  const a = faultAnswer({ kind: "fault", code: "F009", meaning: null, machineId: "m1", machineIds: ["m1"] }, []);
  assert.match(a.rows[0].label, /No fix written down yet for F009/);
  assert.equal(a.rows.filter((r) => /fix/i.test(r.label) && !/No fix/.test(r.label)).length, 0);
});

const card: PartCard = {
  catalog_number: "1756-L83E", series: null,
  stock: [{ plant: "Akron", plant_id: "p1", on_hand: 1, min_qty: 1, bin: "A-01" }, { plant: "Dayton", plant_id: "p2", on_hand: 4, min_qty: 1, bin: null }],
  used: [{ machine_id: "m1", machine: "Filler PLC cell", line: "Filler line 1", qty: 1, critical: true }],
  alternates: [{ catalog_number: "1756-L84E", series: null, kind: "needs_program_change", source_url: "https://vendor.example/lifecycle/1756-L83E" }],
};

test("a part card shows stock, where used and a cited alternate", () => {
  const a = partAnswer(card);
  assert.deepEqual(a.rows.map((r) => r.label), ["1 in stock at Akron (at or below minimum)", "4 in stock at Dayton", "Used on Filler PLC cell", "Alternate: 1756-L84E"]);
  assert.equal(a.rows[2].href, "/machines/m1/parts");
  assert.match(a.rows[3].sublabel ?? "", /needs a program change · source vendor\.example/);
});

test("a part with no stock, no use and no alternates says so", () => {
  const a = partAnswer({ ...card, stock: [], used: [], alternates: [] });
  assert.deepEqual(a.rows.map((r) => r.label), ["Not in any storeroom", "Not on any machine's parts list", "No alternates on file"]);
});
