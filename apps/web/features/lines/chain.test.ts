import { test } from "node:test";
import assert from "node:assert/strict";
import { chainCrumbs } from "./chain";

test("a record shows Plant › Line › Machine › Component and links up the chain", () => {
  assert.deepEqual(chainCrumbs({ plant: { id: "p1", name: "Akron" }, line: { id: "l 1", name: "Filler line 1" }, machine: { id: "m1", name: "Filler" }, component: { id: "d1", name: "ENET_1" } },
    [{ label: "Stops", href: "/incidents" }, { label: "Jam" }]), [
    { label: "Akron", href: "/plants/p1" }, { label: "Filler line 1", href: "/lines/l%201" }, { label: "Filler", href: "/machines/m1" },
    { label: "ENET_1", href: "/devices/d1" }, { label: "Stops", href: "/incidents" }, { label: "Jam" },
  ]);
});

test("missing levels are skipped", () => {
  assert.deepEqual(chainCrumbs({ line: { id: "l1", name: "L" } }, [{ label: "Jam" }]).map((c) => c.label), ["L", "Jam"]);
  assert.deepEqual(chainCrumbs({}, [{ label: "Jam" }]), [{ label: "Jam" }]);
});
