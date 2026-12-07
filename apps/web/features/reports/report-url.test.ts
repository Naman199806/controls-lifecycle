import { test } from "node:test";
import assert from "node:assert/strict";
import { filenameFrom, isReportScope, paperFor, reportApiPath, reportPagePath } from "./report-url";

test("api paths carry format, paper and storerooms", () => {
  assert.equal(reportApiPath("plant", "p1", "xlsx"), "/plants/p1/report?format=xlsx");
  assert.equal(reportApiPath("machine", "m 1", "pdf", { paper: "letter", storeroomIds: ["s1", "s2"] }),
    "/machines/m%201/report?format=pdf&paper=letter&storeroom_id=s1&storeroom_id=s2");
  assert.equal(reportApiPath("machine", "m1", "pdf"), "/machines/m1/report?format=pdf&paper=a4");
});

test("print page path", () => {
  assert.equal(reportPagePath("machine", "mach-filler"), "/reports/machine/mach-filler");
});

test("scope guard", () => {
  assert.ok(isReportScope("plant") && isReportScope("machine"));
  assert.ok(!isReportScope("line"));
});

test("filename from content-disposition", () => {
  assert.equal(filenameFrom('attachment; filename="racklore-risk-plant-1-2026-12-07.xlsx"', "x.xlsx"),
    "racklore-risk-plant-1-2026-12-07.xlsx");
  assert.equal(filenameFrom(null, "fallback.pdf"), "fallback.pdf");
  assert.equal(filenameFrom('attachment; filename="../../etc/passwd"', "safe.pdf"), "safe.pdf");
});

test("paper follows locale", () => {
  assert.equal(paperFor("en-US"), "letter");
  assert.equal(paperFor("fr-CA"), "letter");
  assert.equal(paperFor("de-DE"), "a4");
  assert.equal(paperFor(undefined), "a4");
});
