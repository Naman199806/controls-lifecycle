import { strict as assert } from "node:assert";
import { test } from "node:test";
import {
  domainError, emailDomain, enforceBlocker, normalizeDomain, rangeError,
} from "./logic";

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

test("audit export range", () => {
  assert.equal(rangeError("2026-12-02", "2026-12-01"), "The start date is after the end date.");
  assert.equal(rangeError("2026-12-01", "2026-12-01"), null);
});
