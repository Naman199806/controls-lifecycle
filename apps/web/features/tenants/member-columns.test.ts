import { test } from "node:test";
import assert from "node:assert/strict";
import { filterRows, sortRows, toCsv } from "../../components/ui/data-table/logic";
import { MEMBER_COLUMNS } from "./member-columns";
import type { MemberProfile } from "./logic";

const m = (user_id: string, role: string, name: string | null, email: string | null) => ({ user_id, role, name, email }) as unknown as MemberProfile;
const rows = [m("1", "member", "Zed Tech", "zed@example.com"), m("2", "owner", "Ann Owner", "ann@example.com"), m("3", "admin", null, "bo@example.com")];

test("members sort by name and by role (owner first)", () => {
  assert.deepEqual(sortRows(rows, MEMBER_COLUMNS, { id: "name", dir: "asc" }).map((r) => r.user_id), ["2", "3", "1"]);
  assert.deepEqual(sortRows(rows, MEMBER_COLUMNS, { id: "role", dir: "asc" }).map((r) => r.user_id), ["2", "3", "1"]);
});

test("members filter by role and search email", () => {
  assert.deepEqual(filterRows(rows, MEMBER_COLUMNS, "", { role: "admin" }).map((r) => r.user_id), ["3"]);
  assert.deepEqual(filterRows(rows, MEMBER_COLUMNS, "zed@", {}).map((r) => r.user_id), ["1"]);
});

test("members CSV has name, email and role only", () => {
  const csv = toCsv(sortRows(rows, MEMBER_COLUMNS, { id: "name", dir: "asc" }), MEMBER_COLUMNS).split("\r\n");
  assert.equal(csv[0], "Name,Email,Role");
  assert.equal(csv[1], "Ann Owner,ann@example.com,owner");
  assert.equal(csv[2], "bo@example.com,bo@example.com,admin");
});
