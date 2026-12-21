import { strict as assert } from "node:assert";
import { test } from "node:test";
import {
  absoluteLink, DEFAULT_RETENTION, deletionStage, exportState, fmtBytes, holdLeft, pendingDeletion, recordRetentionErrors,
  retentionErrors,
} from "./logic";
import type { DeletionRequest, TenantExport } from "./types";

test("hold left is readable", () => {
  const now = new Date("2026-12-01T00:00:00Z");
  assert.equal(holdLeft("2026-12-08T04:00:00Z", now), "7 days 4 hours");
  assert.equal(holdLeft("2026-12-02T00:00:00Z", now), "1 day");
  assert.equal(holdLeft("2026-12-01T05:30:00Z", now), "5 hours");
  assert.equal(holdLeft("2026-12-01T00:20:00Z", now), "less than an hour");
  assert.equal(holdLeft("2026-11-30T00:00:00Z", now), "due now");
});

test("a deletion needs a second person", () => {
  const d = (x: Partial<DeletionRequest>) => ({ status: "pending", approved_at: null, you_requested: false, ...x } as DeletionRequest);
  assert.equal(deletionStage(d({ you_requested: true })), "you-wait");
  assert.equal(deletionStage(d({})), "you-approve");
  assert.equal(deletionStage(d({ you_requested: true, approved_at: "2026-12-01T00:00:00Z" })), "approved");
  assert.equal(pendingDeletion([d({ status: "cancelled" }), d({})])?.status, "pending");
  assert.equal(pendingDeletion([d({ status: "cancelled" })]), null);
});

test("export state and helpers", () => {
  const base = { status: "ready", expired: false, download_url: "/x" } as TenantExport;
  assert.deepEqual(exportState(base), { label: "Ready", tone: "success" });
  assert.equal(exportState({ ...base, expired: true, download_url: null }).label, "Link expired");
  assert.equal(exportState({ ...base, status: "pending" }).label, "Preparing");
  assert.equal(exportState({ ...base, status: "failed" }).label, "Failed");
  assert.equal(fmtBytes(48_211_456), "46.0 MB");
  assert.equal(fmtBytes(12), "12 B");
  assert.equal(fmtBytes(2048), "2.0 KB");
  assert.equal(fmtBytes(null), "–");
  assert.equal(absoluteLink("/tenant/exports/1/download?t=a", "https://api.example.com/"), "https://api.example.com/tenant/exports/1/download?t=a");
  assert.equal(absoluteLink("https://x.example.com/a", undefined), "https://x.example.com/a");
});

test("retention: defaults pass, each out-of-range value is named", () => {
  assert.deepEqual(retentionErrors(30, 395, null), []);
  assert.deepEqual(retentionErrors(1, 30, 395), []);
  assert.match(retentionErrors(0, 395, null)[0], /Raw readings/);
  assert.match(retentionErrors(61, 395, null)[0], /1 to 60/);
  assert.match(retentionErrors(30, 29, null)[0], /Per-minute/);
  assert.match(retentionErrors(30, 395, 100)[0], /Per-hour/);
  assert.equal(retentionErrors(30.5, 900, 100).length, 3);
  assert.deepEqual(recordRetentionErrors(365, null), []);
  assert.deepEqual(recordRetentionErrors(2555, 30), []);
  assert.match(recordRetentionErrors(364, null)[0], /one year/);
  assert.match(recordRetentionErrors(365, 7)[0], /Photos/);
  assert.equal(DEFAULT_RETENTION.length, 5);
});
