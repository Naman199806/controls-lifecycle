import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_LINE_KPIS } from "../kpis/demo-data";
import type { KpiLoss, KpiOee } from "../kpis/types";
import { abnormalDowntime, age, downtimeCost, lineCard, median, money, recentDowntime, sortCards } from "./scorecard";

const day = (minutes: number, planned = 1400): KpiOee => ({
  ...DEMO_LINE_KPIS.trend[0], inputs: { ...DEMO_LINE_KPIS.trend[0].inputs, unplanned_downtime_minutes: minutes, planned_production_minutes: planned },
});
const loss = (machine_id: string | null, minutes: number): KpiLoss => ({ ...DEMO_LINE_KPIS.pareto_machine[0], machine_id, minutes });

test("median", () => {
  assert.equal(median([]), null);
  assert.equal(median([5, 1, 3]), 3);
  assert.equal(median([4, 1, 3, 2]), 2.5);
});

test("abnormal downtime: today > 2x the 30-day median, with at least 7 days of history", () => {
  const history = Array.from({ length: 30 }, () => day(40));
  assert.equal(abnormalDowntime([...history, day(81)])!.abnormal, true);
  assert.equal(abnormalDowntime([...history, day(80)])!.abnormal, false, "exactly 2x is not abnormal");
  const r = abnormalDowntime([...history, day(200)])!;
  assert.deepEqual([r.todayMinutes, r.medianMinutes, r.historyDays], [200, 40, 30]);
  assert.equal(abnormalDowntime([...Array.from({ length: 6 }, () => day(10)), day(500)])!.abnormal, false, "too little history");
  assert.equal(abnormalDowntime([...Array.from({ length: 10 }, () => day(0, 0)), day(500)])!.abnormal, false, "idle days are not history");
  assert.equal(abnormalDowntime([...Array.from({ length: 40 }, (_, i) => day(i < 10 ? 1000 : 40)), day(100)])!.medianMinutes, 40, "only the previous 30 days count");
  assert.equal(abnormalDowntime([]), null);
});

test("downtime cost uses each machine's rate and never invents one", () => {
  assert.deepEqual(downtimeCost([loss("a", 90), loss("b", 30), loss(null, 60)], { a: 1200, b: null }), { cost: 1800, costedMinutes: 90, totalMinutes: 180 });
  assert.deepEqual(downtimeCost([loss("b", 30)], {}), { cost: null, costedMinutes: 0, totalMinutes: 30 });
});

test("line card from the KPI report; cards sorted by cost then downtime", () => {
  const c = lineCard({
    lineId: "line-a1", lineName: "Filler line 1", month: DEMO_LINE_KPIS, week: DEMO_LINE_KPIS,
    rates: { "mach-filler": 4800, "mach-press": 900, "mach-robot": 2200 },
    incidents: [{ started_at: "2026-12-05T08:00:00Z" }, { started_at: "2026-12-01T08:00:00Z" }], shift: "Shift A",
  });
  assert.equal(c.hasData, true);
  assert.equal(c.oeeToday, DEMO_LINE_KPIS.trend.at(-1)!.oee);
  assert.equal(c.downtimeHoursWeek, Math.round(recentDowntime(DEMO_LINE_KPIS.trend) / 6) / 10);
  assert.ok(c.costWeek.cost! > 0 && c.topLoss && c.topLoss.minutes > 0);
  assert.deepEqual([c.openIncidents, c.oldestIncidentAt], [2, "2026-12-01T08:00:00Z"]);
  const empty = lineCard({ lineId: "x", lineName: "Aaa", month: null, week: null, rates: {}, incidents: [] });
  assert.equal(empty.hasData, false);
  const cheap = { ...c, lineName: "Bbb", costWeek: { cost: 10, costedMinutes: 1, totalMinutes: 1 } };
  assert.deepEqual(sortCards([empty, cheap, c]).map((x) => x.lineName), ["Filler line 1", "Bbb", "Aaa"]);
});

test("formatting", () => {
  assert.equal(money(12345.6), "$12,346");
  assert.equal(money(null), "—");
  assert.equal(age("2026-12-08T10:00:00Z", new Date("2026-12-08T12:00:00Z")), "2 h");
  assert.equal(age("2026-12-01T10:00:00Z", new Date("2026-12-08T10:00:00Z")), "7 days");
});


test("line filter: remembered pick, all by default, never an empty board", async () => {
  const { filterCards, parseLineFilter } = await import("./scorecard");
  const cards = [{ lineId: "a" }, { lineId: "b" }, { lineId: "c" }];
  assert.deepEqual(parseLineFilter(null), { mode: "all" });
  assert.deepEqual(parseLineFilter("{bad"), { mode: "all" });
  assert.deepEqual(parseLineFilter(JSON.stringify({ mode: "pick", ids: [] })), { mode: "all" });
  const f = parseLineFilter(JSON.stringify({ mode: "pick", ids: ["c", "a", 3] }));
  assert.deepEqual(f, { mode: "pick", ids: ["c", "a"] });
  assert.deepEqual(filterCards(cards, f).map((c) => c.lineId), ["a", "c"]);
  assert.equal(filterCards(cards, { mode: "pick", ids: ["gone"] }).length, 3);
});
