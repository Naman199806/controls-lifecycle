import assert from "node:assert/strict";
import test from "node:test";
import { composeNote, isEmptyDraft, rankCauses, readDraft, spareWhere, splitSteps, writeDraft } from "./fault-logic";
import type { FloorCard } from "./types";

const card = {
  machine: { id: "m", name: "Filler", line_id: "l", line_name: "L", plant_id: "p", plant_name: "P" },
  open_faults: [], sops: [], recent_logs: [], fetched_at: "2026-01-01T00:00:00Z",
  fixes: [
    { source: "incident", id: "a", title: "Low air", fix: "Replaced the cracked air line.", fault_code: "F-217", done_at: "2026-01-02T00:00:00Z" },
    { source: "work_order", id: "b", title: "WO-1", fix: "Swapped output card 1756-OB16E.", fault_code: null, done_at: "2026-01-09T00:00:00Z" },
    { source: "incident", id: "c", title: "Low air 2", fix: "replaced the cracked air line.", fault_code: "F-217", done_at: "2026-01-05T00:00:00Z" },
  ],
  spares: [{ catalog_number: "1756OB16E", series: null, raw_catalog_number: "1756-OB16E", installed: 1, on_shelf: 2, locations: [{ storeroom: "Crib", bin: "B-8" }] }],
  line_main: [{ label: "line main", title: "Low air, F-217", kind: "t", revision: "B", text: "1. Check regulator\n2. Reset F-217", library_item_id: null, workspace_item_id: null }],
} as unknown as FloorCard;

test("causes are ranked by fixes done for this code, then count", () => {
  const c = rankCauses(card, "f-217");
  assert.equal(c[0].fix, "Replaced the cracked air line.");
  assert.equal(c[0].times, 2);
  assert.deepEqual(c[0].steps, ["Check regulator", "Reset F-217"]);
  assert.match(c[0].stepsSource ?? "", /revision B/);
  assert.equal(c[0].cites.length, 2);
  assert.equal(c[1].spares.length, 1);
  assert.equal(spareWhere(c[1].spares[0]), "Crib B-8");
});
test("steps split on lines and numbers", () => assert.deepEqual(splitSteps("1. a\n2) b\n- c"), ["a", "b", "c"]));
test("draft round trips, empty draft is removed, junk is ignored", () => {
  const m = new Map<string, string>();
  const s = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
  writeDraft(s, "k", { note: "x", steps: ["a"], parts: [], minutes: 15 });
  assert.equal(readDraft(s, "k")?.minutes, 15);
  writeDraft(s, "k", { note: " ", steps: [], parts: [], minutes: null });
  assert.equal(readDraft(s, "k"), null);
  m.set("k", "{bad");
  assert.equal(readDraft(s, "k"), null);
  assert.ok(isEmptyDraft({ note: "", steps: [], parts: [], minutes: null }));
  assert.equal(composeNote({ note: "ok", steps: ["Check regulator."] }), "Check regulator. ok");
});
