import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/all";
import { sentence, timeLeft } from "./logic";

const t = translator("en");
const now = new Date("2026-11-30T08:00:00Z");
const base = { catching_up: true, values_up_to: "2026-11-28T14:00:00Z", seconds_left: 7200 };

test("says how far the values are in and about how long is left", () => {
  assert.equal(sentence(base, t, "en", now, "UTC"), "Catching up: values up to Saturday 14:00 are in. About 2 hours left.");
});

test("no measured rate: no time", () => {
  assert.equal(sentence({ ...base, seconds_left: null }, t, "en", now, "UTC"), "Catching up: values up to Saturday 14:00 are in.");
});

test("nothing to say when nothing is catching up", () => {
  assert.equal(sentence({ catching_up: false, values_up_to: null, seconds_left: null }, t, "en", now), null);
});

test("minutes and hours, one and many", () => {
  assert.equal(timeLeft(10, t), "About 1 minute left.");
  assert.equal(timeLeft(1500, t), "About 25 minutes left.");
  assert.equal(timeLeft(3700, t), "About 1 hour left.");
});

test("older than six days carries the date, and Spanish has its own words", () => {
  const old = sentence({ ...base, values_up_to: "2026-11-20T14:00:00Z" }, t, "en", now, "UTC") ?? "";
  assert.match(old, /Friday 20 November/);
  assert.match(sentence(base, translator("es"), "es", now, "UTC") ?? "", /^Poniéndose al día: .*sábado.*Quedan unas 2 horas\.$/);
});
