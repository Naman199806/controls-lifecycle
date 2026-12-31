import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { analyze, autoMap, decideDates, decideNumbers, findHeader, numberForms, parseDelimited, parseDuration, parseTime, readNumericDate, readTable } from "./stop-log";

const csv = readFileSync(fileURLToPath(new URL("./fixtures/line-4-stops.csv", import.meta.url)), "utf8");

test("parseDelimited handles quotes, tabs and semicolons", () => {
  assert.deepEqual(parseDelimited('a,"b,c",d\n1,2,3'), [["a", "b,c", "d"], ["1", "2", "3"]]);
  assert.deepEqual(parseDelimited("a\tb\n1\t2"), [["a", "b"], ["1", "2"]]);
  assert.deepEqual(parseDelimited("a;b\n1;2"), [["a", "b"], ["1", "2"]]);
  assert.deepEqual(parseDelimited('x,"say ""hi"""'), [["x", 'say "hi"']]);
});

test("times and durations", () => {
  assert.equal(parseTime("2026-11-02 06:10", "month_first"), Date.UTC(2026, 10, 2, 6, 10));
  assert.equal(parseTime("11/02/2026 6:10 PM", "month_first"), Date.UTC(2026, 10, 2, 18, 10));
  assert.equal(parseTime("02/11/2026 06:10", "day_first"), Date.UTC(2026, 10, 2, 6, 10));
  assert.equal(parseTime("nope", "month_first"), null);
  assert.equal(parseDuration("00:30:00", "x"), 30);
  assert.equal(parseDuration("45", "Downtime (min)"), 45);
  assert.equal(parseDuration("90", "Duration (sec)"), 1.5);
  assert.equal(parseDuration("12,5", "Minutos"), 12.5);
  assert.equal(parseDuration("1,5 h", "Duration"), 90);
  assert.equal(parseDuration("1,250", "Duration (sec)"), 1250 / 60);
});

test("finds the header under a title row and maps the columns", () => {
  const t = readTable(csv);
  const h = findHeader(t);
  assert.equal(h, 1);
  const m = autoMap(t[h]);
  assert.equal(m.start, 1); assert.equal(m.end, 2); assert.equal(m.machine, 0); assert.equal(m.reason, 3);
});

test("synthetic stop log to the one-page result", () => {
  const t = readTable(csv);
  const r = analyze(t, 1, autoMap(t[1]), "month_first");
  assert.equal(r.stops, 7);
  assert.equal(r.totalMinutes, 165);
  assert.deepEqual(r.perDay.map((d) => [d.date, d.minutes]), [["2026-11-02", 60], ["2026-11-03", 55], ["2026-11-04", 0], ["2026-11-05", 50]]);
  assert.equal(r.baseline.days, 4);
  assert.equal(r.baseline.from, "2026-11-02"); assert.equal(r.baseline.to, "2026-11-05");
  assert.equal(r.baseline.minutesPerDay, 41.3);
  assert.equal(r.mttrMinutes, 23.6);
  assert.equal(r.biggest?.machine, "FILLER_01");
  assert.equal(r.biggest?.reason, "Bowl low level");
  assert.equal(r.biggest?.count, 4); assert.equal(r.biggest?.minutes, 120);
});

test("every skipped row is listed with its reason and file row number", () => {
  const t = readTable(csv);
  const r = analyze(t, 1, autoMap(t[1]), "month_first");
  const why = (row: number) => r.skipped.find((s) => s.row === row)?.reason;
  assert.match(why(6) ?? "", /same as row 5/);
  assert.match(why(7) ?? "", /no end time/);
  assert.match(why(10) ?? "", /ends before it starts/);
  assert.match(why(12) ?? "", /start time/);
  assert.equal(r.skipped.length, 4);
  assert.equal(r.rowsRead, 11);
});

test("a duration column works without an end time", () => {
  const t = readTable("Machine,Start,Minutes\nA,2026-01-01 08:00,12\nA,2026-01-01 09:00,8");
  const m = autoMap(t[0]);
  assert.equal(m.duration, 2);
  const r = analyze(t, 0, m, "month_first");
  assert.equal(r.totalMinutes, 20);
});

// brief 394: the same table of examples as the parser, so the browser and the server never drift
const TABLE = JSON.parse(readFileSync(fileURLToPath(new URL("../../../../packages/parser/tests/fixtures/reading_examples.json", import.meta.url)), "utf8"));

test("numbers and number columns read as the parser reads them", () => {
  for (const c of TABLE.numbers) {
    const got = numberForms(c.text);
    assert.equal(got["."] ?? null, c.point === null ? null : Number(c.point), `point ${c.text}`);
    assert.equal(got[","] ?? null, c.comma === null ? null : Number(c.comma), `comma ${c.text}`);
  }
  for (const c of TABLE.columns) {
    const r = decideNumbers(c.values, c.choice, c.hint);
    assert.deepEqual([r.decimal, r.source, r.example], [c.decimal, c.source, c.example], c.values.join(" | "));
  }
});

test("dates and date columns read as the parser reads them", () => {
  for (const c of TABLE.dates) for (const order of ["month_first", "day_first"] as const) {
    const got = readNumericDate(c.text, order);
    assert.equal(got === null ? null : new Date(got).toISOString().slice(0, 10), c[order], `${c.text} ${order}`);
  }
  for (const c of TABLE.date_columns) {
    const r = decideDates(c.values, c.choice);
    assert.deepEqual([r.order, r.source, r.example], [c.order, c.source, c.example], c.values.join(" | "));
  }
});

test("an ambiguous column is said, with the other reading", () => {
  const t = readTable("Machine,Start,Seconds\nA,05/06/2026 08:00,\"1,250\"");
  const r = analyze(t, 0, autoMap(t[0]));
  assert.deepEqual(r.readings.map((n) => [n.column, n.value, n.other]), [["Start", "2026-05-06", "2026-06-05"], ["Seconds", "1250", "1.25"]]);
  assert.equal(analyze(t, 0, autoMap(t[0]), "day_first", ",").perDay[0].date, "2026-06-05");
});
