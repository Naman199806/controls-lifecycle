import { strict as assert } from "node:assert";
import { test } from "node:test";
import {
  absoluteLink, domainError, emailDomain, enforceBlocker, exportState, fmtBytes, holdLeft, normalizeDomain, pendingDeletion,
  rangeError, retentionErrors,
} from "./logic";
import type { DeletionRequest, TenantExport } from "./types";

test("domains: normalized, validated, public mail refused", () => {
  assert.equal(normalizeDomain(" @Plant.Example.com. "), "plant.example.com");
  assert.equal(domainError("plant.example.com"), null);
  assert.match(domainError("")!, /Enter/);
  assert.match(domainError("localhost")!, /does not look/);
  assert.match(domainError("Gmail.com")!, /public mail/);
  assert.equal(emailDomain("Ann@Plant.Example.com"), "plant.example.com");
  assert.equal(emailDomain("nobody"), null);
});

test("SSO required only from an SSO session in the domain", () => {
  assert.equal(enforceBlocker(true, "a@plant.example.com", "Plant.Example.com", "Microsoft Entra ID"), null);
  assert.match(enforceBlocker(false, "a@plant.example.com", "plant.example.com", "Microsoft Entra ID")!, /Sign in with Microsoft Entra ID/);
  assert.match(enforceBlocker(true, "a@other.example.org", "plant.example.com", "Google Workspace")!, /@plant.example.com/);
});

test("hold left is readable", () => {
  const now = new Date("2026-12-01T00:00:00Z");
  assert.equal(holdLeft("2026-12-08T04:00:00Z", now), "7 days 4 hours");
  assert.equal(holdLeft("2026-12-02T00:00:00Z", now), "1 day");
  assert.equal(holdLeft("2026-12-01T05:30:00Z", now), "5 hours");
  assert.equal(holdLeft("2026-12-01T00:20:00Z", now), "less than an hour");
  assert.equal(holdLeft("2026-11-30T00:00:00Z", now), "due now");
});

test("export state and helpers", () => {
  const base = { status: "ready", expired: false, download_url: "/x" } as TenantExport;
  assert.deepEqual(exportState(base), { label: "Ready", tone: "success" });
  assert.equal(exportState({ ...base, expired: true, download_url: null }).label, "Link expired");
  assert.equal(exportState({ ...base, status: "pending" }).label, "Preparing");
  assert.equal(exportState({ ...base, status: "failed" }).label, "Failed");
  assert.equal(fmtBytes(48_211_456), "46.0 MB");
  assert.equal(fmtBytes(null), "–");
  assert.equal(absoluteLink("/tenant/exports/1/download?t=a", "https://api.example.com/"), "https://api.example.com/tenant/exports/1/download?t=a");
  assert.equal(rangeError("2026-12-02", "2026-12-01"), "The start date is after the end date.");
  assert.equal(rangeError("2026-12-01", "2026-12-01"), null);
  const d = (status: DeletionRequest["status"]) => ({ status } as DeletionRequest);
  assert.equal(pendingDeletion([d("cancelled"), d("pending")])?.status, "pending");
  assert.equal(pendingDeletion([d("cancelled")]), null);
});

test("retention: defaults pass, each out-of-range value is named", () => {
  assert.deepEqual(retentionErrors(30, 395, null), []);
  assert.deepEqual(retentionErrors(1, 30, 395), []);
  assert.match(retentionErrors(0, 395, null)[0], /Raw readings/);
  assert.match(retentionErrors(61, 395, null)[0], /1 to 60/);
  assert.match(retentionErrors(30, 29, null)[0], /Per-minute/);
  assert.match(retentionErrors(30, 395, 100)[0], /Per-hour/);
  assert.equal(retentionErrors(30.5, 900, 100).length, 3);
});
