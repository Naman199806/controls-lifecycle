import { test } from "node:test";
import assert from "node:assert/strict";
import en from "../../messages/connect/en.json" with { type: "json" };
import es from "../../messages/connect/es.json" with { type: "json" };
import { translator } from "../../lib/i18n/all";
import {
  approveBody, cycleFor, groupNow, groupRule, groupTitle, heldText, itemKey, toTurnOn, valuesMissing, waitingCount, whyText,
} from "./signal-groups";
import { signalMock } from "./signal-mock";

const t = translator("en");
const plan = () => signalMock().plan("line-a1");

test("a group shows its rule, its tags and the value of each", () => {
  const p = plan();
  const state = p.groups.find((g) => g.role === "run_state")!;
  assert.equal(groupTitle(t, state, state.items.length), "Run state (tag “State”) on 3 machines of the kind “Filler”");
  assert.equal(groupRule(t, state), "The tag “State” on each machine says whether it runs: 1 = running, 0 = stopped, 2 = idle, 3 = faulted.");
  assert.ok(state.items.every((i) => i.value != null));
});

test("a held group names the machine, and taking it out frees the rest", () => {
  const count = plan().groups.find((g) => g.held.length)!;
  assert.match(heldText(t, count.held)[0], /Filler 3 says it is running while its counter stands still/);
  const all = groupNow(count, new Set(), {});
  assert.equal(all.ready, false);
  const out = new Set(count.items.filter((i) => i.machine_name === "Filler 3").map(itemKey));
  const rest = groupNow(count, out, {});
  assert.equal(rest.items.length, 2);
  assert.equal(rest.held.length, 0);
});

test("a good count waits for the ideal cycle time, one for the group or one for a machine", () => {
  const good = plan().groups.find((g) => g.role === "good_count")!;
  const free = { ...good, held: [] };
  assert.equal(groupNow(free, new Set(), {}).ready, false);
  const cycles = { [good.key]: "0,5", [itemKey(good.items[0])]: "2" };
  assert.equal(groupNow(free, new Set(), cycles).ready, true);
  assert.deepEqual(approveBody(free.items, cycles, free).items.map((i) => i.ideal_cycle_seconds), [2, 0.5, 0.5]);
  assert.equal(cycleFor(good.items[0], {}, { ...good, ideal_cycle_seconds: 4 }), 4);
});

test("approve covers one group, undo takes one machine or the whole approval", () => {
  const api = signalMock();
  const before = api.plan("line-a1");
  const fault = before.groups.find((g) => g.role === "fault_code")!;
  const { approval_id } = api.approve("line-a1", approveBody(fault.items, {}, fault));
  let now = api.plan("line-a1");
  assert.equal(now.approved[0].items.length, 3);
  assert.equal(waitingCount(now), waitingCount(before) - 3);
  assert.equal(toTurnOn(now).length, 1);
  api.undo("line-a1", { approval_id, machine_id: fault.items[1].machine_id });
  now = api.plan("line-a1");
  assert.equal(now.approved[0].items.length, 2);
  assert.equal(now.groups.find((g) => g.role === "fault_code")!.items.length, 1);
  api.undo("line-a1", { approval_id });
  assert.equal(api.plan("line-a1").approved.length, 0);
});

test("a spelling is a question until answered; a single says why", () => {
  const api = signalMock();
  const p = api.plan("line-a1");
  assert.equal(p.names[0].name, "Caper");
  assert.match(whyText(t, p.singles[0])[0], /is 17, which this signal cannot show/);
  assert.equal(valuesMissing(p), false);
  api.answer("Caper", p.names[0].closest_machine_id!);
  assert.equal(api.plan("line-a1").names.length, 0);
});

test("every sentence exists in Spanish too", () => {
  const keys = (words: object) => Object.keys(words).filter((k) => k.startsWith("signals.")).sort();
  assert.deepEqual(keys(es), keys(en));
  assert.ok(keys(en).length > 60);
});
