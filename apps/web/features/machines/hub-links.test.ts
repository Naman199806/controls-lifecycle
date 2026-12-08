import { test } from "node:test";
import assert from "node:assert/strict";
import { lineHubLinks, machineHubLinks } from "./hub-links";

test("line links: onboard, floor app and that line's labels", () => {
  assert.deepEqual(lineHubLinks("line 1"), [
    { key: "onboard", label: "Onboard this line", href: "/onboard?line=line%201" },
    { key: "floor", label: "Open on the floor", href: "/floor" },
    { key: "labels", label: "Labels", href: "/floor/labels?line=line%201" },
  ]);
});

test("machine links open the floor card for the machine and its line's labels", () => {
  assert.deepEqual(machineHubLinks("m/1", "l1"), [
    { key: "onboard", label: "Onboard this line", href: "/onboard?line=l1" },
    { key: "floor", label: "Open on the floor", href: "/floor?m=m%2F1" },
    { key: "labels", label: "Labels", href: "/floor/labels?line=l1" },
  ]);
});

test("machine without a known line drops the line links but keeps the floor card", () => {
  assert.deepEqual(machineHubLinks("m1", null).map((l) => l.href), ["/floor?m=m1", "/floor/labels"]);
});
