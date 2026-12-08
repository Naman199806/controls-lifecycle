import { test } from "node:test";
import assert from "node:assert/strict";
import { readLastLine, routeContext, siblingHref, writeLastLine, type StorageLike } from "./context";

test("route context: plant, line, machine from the URL", () => {
  assert.deepEqual(routeContext("/plants/plant-akron"), { kind: "plant", id: "plant-akron" });
  assert.deepEqual(routeContext("/plants/plant-akron/roadmap"), { kind: "plant", id: "plant-akron" });
  assert.deepEqual(routeContext("/lines/line-a1/shift"), { kind: "line", id: "line-a1" });
  assert.deepEqual(routeContext("/voice/line-a1"), { kind: "line", id: "line-a1" });
  assert.deepEqual(routeContext("/machines/m%201/process"), { kind: "machine", id: "m 1" });
  assert.deepEqual(routeContext("/hmi/setup/mach-press"), { kind: "machine", id: "mach-press" });
  assert.deepEqual(routeContext("/cad", "?machine=mach-press"), { kind: "machine", id: "mach-press" });
  assert.deepEqual(routeContext("/reports/machine/mach-press"), { kind: "machine", id: "mach-press" });
  assert.equal(routeContext("/plants"), null);
  assert.equal(routeContext("/lines"), null);
  assert.equal(routeContext("/cad"), null);
  assert.equal(routeContext("/"), null);
});

test("sibling switch keeps the section, drops record ids", () => {
  assert.equal(siblingHref("/lines/a/shift", "line", "a", "b"), "/lines/b/shift");
  assert.equal(siblingHref("/lines/a", "line", "a", "b"), "/lines/b");
  assert.equal(siblingHref("/lines/a/sops/sop-1", "line", "a", "b"), "/lines/b/sops");
  assert.equal(siblingHref("/machines/m1/troubleshoot", "machine", "m1", "m2"), "/machines/m2/troubleshoot");
  assert.equal(siblingHref("/cad", "machine", "m1", "m2"), "/machines/m2", "off-hub pages go to the sibling's hub");
});

function memory(): StorageLike & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => { data.set(k, v); } };
}

test("last line is remembered per user", () => {
  const s = memory();
  writeLastLine("line-a1", "u1", s);
  assert.equal(readLastLine("u1", s), "line-a1");
  assert.equal(readLastLine("u2", s), null);
  writeLastLine("line-b", null, s);
  assert.equal(readLastLine(null, s), "line-b");
});

test("storage failures never throw", () => {
  const broken: StorageLike = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("full"); } };
  assert.equal(readLastLine("u1", broken), null);
  assert.doesNotThrow(() => writeLastLine("x", "u1", broken));
  assert.equal(readLastLine("u1", null), null);
});
