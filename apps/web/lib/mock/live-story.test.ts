/** Brief 387: the sample Live page tells one story. The act-now card, the KPI panel and the machine cards are read at
 *  the same instant and must agree, and no sample number may be impossible (performance above 100 %). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveKpisMock } from "../../features/live/kpi-mock";
import { simulateLine } from "../../features/live/mock";

const DAY = "2026-12-01T00:00:00.000Z";
const LINE = [{ id: "mach-filler", name: "Filler PLC cell" }, { id: "mach-press", name: "Cap press" }, { id: "mach-robot", name: "Palletizing robot" }];
/** Every minute of two hours: both halves of the story, many times over. */
const INSTANTS = Array.from({ length: 120 }, (_, i) => Date.parse("2026-12-01T08:00:30Z") + i * 60_000);

test("the KPI panel and the machine cards name the same machines and agree on what each is doing", () => {
  for (const line of [LINE, undefined]) {
    for (const now of INSTANTS) {
      const cards = simulateLine("line-a1", "Filler line 1", now, DAY, line);
      const kpis = liveKpisMock("line-a1", "Filler line 1", now, line);
      for (const k of kpis.machines) {
        const card = cards.machines.find((m) => m.id === k.id);
        assert.ok(card, `no card for ${k.id}`);
        assert.equal(card.name, k.name);
        assert.equal(card.state, k.state, `${k.name} at ${new Date(now).toISOString()}`);
      }
    }
  }
});

test("'has been stopped N min' is only said of a machine whose card says stopped, for the same N", () => {
  let said = 0;
  for (const now of INSTANTS) {
    const cards = simulateLine("line-a1", "Filler line 1", now, DAY, LINE);
    const act = liveKpisMock("line-a1", "Filler line 1", now, LINE).act_now;
    if (!act) continue;
    said++;
    const card = cards.machines.find((m) => m.id === act.machine_id)!;
    assert.equal(card.state, "stopped");
    assert.equal(Math.round(card.duration_seconds! / 60), act.stopped_minutes);
    assert.ok(act.title.startsWith(`${card.name} has been stopped ${act.stopped_minutes} min`), act.title);
    assert.ok(act.ticket.title.startsWith(card.name), act.ticket.title);
    assert.ok(card.downtime_minutes_today! >= act.stopped_minutes!);
  }
  assert.ok(said > 0);
});

test("no sample ratio is above 100 %", () => {
  for (const now of INSTANTS) {
    const k = liveKpisMock("line-a1", "Filler line 1", now, LINE);
    for (const b of [k.oee, ...k.machines.map((m) => m.oee)]) {
      for (const v of [b.availability, b.performance, b.quality, b.oee]) assert.ok(v != null && v <= 1, String(v));
      assert.deepEqual(b.warnings, []);
    }
  }
});

test("a line with one machine has no second row in the panel", () => {
  const k = liveKpisMock("l", "Line", INSTANTS[0], [LINE[0]]);
  assert.deepEqual(k.machines.map((m) => m.id), ["mach-filler"]);
});
