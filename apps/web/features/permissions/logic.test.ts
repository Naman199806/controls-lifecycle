import { test } from "node:test";
import assert from "node:assert/strict";
import {
  cellText, groupByDomain, overridesFromMatrix, linkExpiry, linkLastOpened, linkTarget, roleLabel, timeoutLabel, toggleCell,
} from "./logic";
import { MOCK_PERMISSIONS } from "./mock";

const matrix = () => structuredClone(MOCK_PERMISSIONS.matrix);

test("the sample matrix covers every area and every role", () => {
  const groups = groupByDomain(MOCK_PERMISSIONS.matrix, MOCK_PERMISSIONS.domains);
  assert.deepEqual(groups.map((g) => g.id), ["tickets", "projects", "line_book", "routing", "connections", "plant_settings"]);
  for (const row of MOCK_PERMISSIONS.matrix) assert.deepEqual(Object.keys(row.roles).sort(), MOCK_PERMISSIONS.roles.map((r) => r.id).sort());
});

test("cell text says plainly what a cell means", () => {
  const row = matrix().find((r) => r.action === "tickets.close")!;
  assert.equal(cellText(row.roles.maintenance), "Allowed");
  assert.equal(cellText(row.roles.quality), "Not allowed");
  row.roles.maintenance = { ...row.roles.maintenance, allowed: false, tightened: true };
  assert.equal(cellText(row.roles.maintenance), "Removed by an admin");
  const safety = matrix().find((r) => r.action === "line_book.approve.safety")!;
  assert.equal(cellText(safety.roles.quality), "Allowed (safety rule)");
});

test("an admin can only take a permission away, and never from a safety rule", () => {
  const m = matrix();
  const closed = toggleCell(m, "tickets.close", "maintenance");
  assert.equal(closed.find((r) => r.action === "tickets.close")!.roles.maintenance.allowed, false);
  assert.equal(toggleCell(closed, "tickets.close", "maintenance").find((r) => r.action === "tickets.close")!.roles.maintenance.allowed, true);   // put back
  assert.equal(toggleCell(m, "routing.edit", "maintenance"), m);                                                                                // not a default: cannot add
  assert.equal(toggleCell(m, "line_book.approve.safety", "quality"), m);                                                                       // locked
});

test("the overrides sent to the server are exactly the removed defaults", () => {
  let m = matrix();
  assert.deepEqual(overridesFromMatrix(m), []);
  m = toggleCell(toggleCell(m, "tickets.close", "maintenance"), "connections.edit", "controls");
  assert.deepEqual(overridesFromMatrix(m), [{ action: "connections.edit", role: "controls" }, { action: "tickets.close", role: "maintenance" }]);
});

test("labels", () => {
  assert.equal(roleLabel(MOCK_PERMISSIONS.roles, "line_owner"), "Supervisor or engineer");
  assert.equal(timeoutLabel(30), "30 minutes");
  assert.equal(timeoutLabel(60), "1 hour");
  assert.equal(timeoutLabel(480), "8 hours");
  assert.equal(timeoutLabel(1440), "24 hours");
});

test("link expiry reads as days left, expired or revoked", () => {
  const now = new Date("2026-12-14T12:00:00Z");
  assert.equal(linkExpiry({ expires_at: "2026-12-21T12:00:00Z", status: "active" }, now), "in 7 days");
  assert.equal(linkExpiry({ expires_at: "2026-12-15T09:00:00Z", status: "active" }, now), "tomorrow");
  assert.equal(linkExpiry({ expires_at: "2026-12-14T18:00:00Z", status: "active" }, now), "today");
  assert.equal(linkExpiry({ expires_at: "2026-12-10T12:00:00Z", status: "expired" }, now), "expired");
  assert.equal(linkExpiry({ expires_at: null, status: "revoked" }, now), "revoked");
  assert.equal(linkExpiry({ expires_at: null, status: "active" }, now), "never");
});

test("last opened and target", () => {
  const now = new Date("2026-12-14T12:00:00Z");
  assert.equal(linkLastOpened({ last_opened_at: null, open_count: 0 }, now), "never opened");
  assert.equal(linkLastOpened({ last_opened_at: "2026-12-14T11:00:00Z", open_count: 3 }, now), "1 hour ago · 3 opens");
  assert.equal(linkLastOpened({ last_opened_at: "2026-12-12T12:00:00Z", open_count: 1 }, now), "2 days ago · 1 open");
  assert.equal(linkTarget({ kind: "board", plant_name: "Plant 1", ticket_number: null, ticket_title: null, label: "Shift board" }), "Shift board · Plant 1");
  assert.equal(linkTarget({ kind: "guest", plant_name: "Plant 1", ticket_number: 42, ticket_title: "Servo fault", label: "Guest" }), "Ticket 42: Servo fault");
});
