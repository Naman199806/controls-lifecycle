import test from "node:test";
import assert from "node:assert/strict";
import { sourceTranslator } from "../../lib/i18n/source-catalog";
import { changes, headline, SHOWN, type Stretch } from "./logic";

const t = sourceTranslator("en");
const when = (iso: string) => iso.slice(11, 16);
const s = (source: "live" | "export", a: number, chosen = false): Stretch =>
  ({ source, start: `2026-12-01T${String(a).padStart(2, "0")}:00:00Z`, end: `2026-12-01T${String(a + 1).padStart(2, "0")}:00:00Z`, chosen });

test("says the one source, and that an export beside live is not added", () => {
  assert.equal(headline({ source: "export", stretches: [] }, t), "Source: the plant's export.");
  assert.equal(headline({ source: "live", stretches: [] }, t), "Source: the live connection.");
  assert.match(headline({ source: "live", export_present: true, stretches: [] }, t)!, /is not added/);
  assert.equal(headline({ source: "none", stretches: [] }, t), null);
});

test("lists where it changes, the latest stretches only", () => {
  const got = changes({ source: "both", stretches: [s("export", 1), s("live", 2)] }, t, when);
  assert.deepEqual(got, ["01:00 to 02:00: plant's export", "02:00 to 03:00: live connection"]);
  assert.deepEqual(changes({ source: "live", stretches: [s("live", 1)] }, t, when), []);
  assert.match(changes({ source: "export", stretches: [s("export", 1, true)] }, t, when)[0], /chosen by a person/);
  const many = Array.from({ length: SHOWN + 3 }, (_, i) => s(i % 2 ? "live" : "export", i));
  assert.equal(changes({ source: "both", stretches: many }, t, when).length, SHOWN);
});
