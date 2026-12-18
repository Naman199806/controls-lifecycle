import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { worstPair, distance } from "./cvd";
import { MAX_SERIES, SERIES_HEX, SERIES_ROLES, TOKEN, toneAgainst, toneOfChange, markColor } from "./theme";

const css = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");

test("every colour the charts use is a token that exists, with the same hex", () => {
  for (const t of Object.values(TOKEN)) {
    const m = css.match(new RegExp(`${t.token}:\\s*(#[0-9a-fA-F]{6})`));
    assert.ok(m, `${t.token} is defined in globals.css`);
    assert.equal(m![1].toLowerCase(), t.hex);
    assert.equal(t.css, `var(${t.token})`);
  }
});

test("at most five series colours, none of them the warning colour", () => {
  assert.ok(SERIES_ROLES.length <= 5 && MAX_SERIES === SERIES_ROLES.length);
  assert.ok(!(SERIES_ROLES as readonly string[]).includes("warn"));
});

test("series colours stay apart under every kind of colour blindness, and from the warning colour", () => {
  const w = worstPair(SERIES_HEX);
  assert.ok(w.distance >= 15, `closest pair ${w.a}/${w.b} under ${w.vision} is only ${w.distance.toFixed(1)}`);
  for (const hex of SERIES_HEX.slice(0, 2)) assert.ok(distance(hex, TOKEN.warn.hex, "deuteranopia") >= 15);
});

test("worse is the warning colour, by the KPI's direction", () => {
  assert.equal(toneAgainst("oee", 70, 85), "warn"); // up is better, below goal
  assert.equal(toneAgainst("oee", 90, 85), "good");
  assert.equal(toneAgainst("downtime_minutes", 120, 60), "warn"); // down is better, above goal
  assert.equal(toneAgainst("downtime_minutes", 30, 60), "good");
  assert.equal(toneAgainst("oee", null, 85), "neutral");
  assert.equal(toneAgainst("oee", 70, null), "neutral");
  assert.equal(toneOfChange("oee", -2), "warn");
  assert.equal(toneOfChange("downtime_minutes", -5), "good");
  assert.equal(toneOfChange("downtime_minutes", 5), "warn");
  assert.equal(markColor("warn", "x"), TOKEN.warn.css);
  assert.equal(markColor("good", "x"), "x");
});
