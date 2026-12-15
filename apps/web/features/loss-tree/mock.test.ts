import { test } from "node:test";
import assert from "node:assert/strict";
import { mockLoss } from "./mock";
import { asInput, retire } from "./logic";

// The demo is one in-memory plant, so the flow runs in order in one test.
test("demo flow: sample tree, map, unmapped by minutes, go live, approval publishes", async () => {
  assert.equal((await mockLoss.overview()).tree.exists, false);
  const t = await mockLoss.start();
  assert.equal(t.sample, true);
  assert.equal(new Set(t.reasons.map((r) => r.big_loss)).size, 7);
  await assert.rejects(() => mockLoss.start(), /already has a loss tree/);

  const nodes = t.nodes.map(asInput);
  const jam = nodes.find((n) => n.name === "Jam at infeed")!;
  const valve = nodes.find((n) => n.name === "Valve or seal failure")!;
  await assert.rejects(() => mockLoss.save(nodes.filter((n) => n.id !== jam.id)), /retired, never deleted/);

  const before = await mockLoss.unmapped();
  assert.deepEqual(before.items.map((i) => [i.code, i.minutes]).slice(0, 2), [["F30", 90], ["F21", 50]]);
  const csv = "code,reason,machine\nF21,Minor stop > Infeed > Jam at infeed,Filler 2\nF30,Breakdown > Filler > Valve or seal failure,Filler 2\nF99,Nope,Filler 2\n";
  const dry = await mockLoss.importMap(csv, false);
  assert.equal(dry.lines.length, 2);
  assert.equal(dry.errors.length, 1);
  await mockLoss.importMap(csv, true);
  assert.deepEqual((await mockLoss.unmapped()).items.map((i) => i.code), ["F07", "F31"]);
  assert.equal((await mockLoss.suggest("m-filler", "f021"))?.name, "Jam at infeed");
  assert.equal(await mockLoss.suggest("m-capper", "F21"), null);
  assert.ok(valve);

  await mockLoss.goLive();
  await assert.rejects(() => mockLoss.save(nodes), /change request/);
  const fmt = nodes.find((n) => n.name === "Format change")!;
  const proposed = { nodes: retire(nodes, jam.id, fmt.id) };
  const pv = await mockLoss.preview("tree", proposed);
  assert.equal(pv.stops_moved, 2);
  const row = (k: string) => pv.rows.find((r) => r.loss === k)!;
  assert.deepEqual([row("minor_stops").before, row("minor_stops").after, row("setup_changeover").after], [50, 0, 50]);

  const c = await mockLoss.propose({ target: "tree", proposed, title: "Fold jams into changeover", reason: "Caused by format changes", submit: true, your_name: "Rae" });
  assert.equal(c.status, "in_review");
  const [prod, qual] = c.teams;
  await assert.rejects(() => mockLoss.decide(c.id, prod.team_id, "reject", "", "Pat"), /reason/);
  assert.equal((await mockLoss.decide(c.id, prod.team_id, "approve", "", "Production lead (demo)")).status, "in_review");
  const done = await mockLoss.decide(c.id, qual.team_id, "approve", "", "Quality lead (demo)");
  assert.equal(done.status, "published");
  const after = await mockLoss.overview();
  assert.equal(after.tree.version, 2);
  assert.ok(!after.tree.reasons.some((r) => r.id === jam.id));
  assert.equal((await mockLoss.faultMap()).find((m) => m.code_key === "f21")?.big_loss, "setup_changeover");
});
