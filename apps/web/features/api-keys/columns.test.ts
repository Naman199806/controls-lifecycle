import { test } from "node:test";
import assert from "node:assert/strict";
import { filterRows, sortRows, toCsv } from "../../components/ui/data-table/logic";
import { KEY_COLUMNS } from "./columns";
import { seedKeys } from "./mock-keys";

const keys = seedKeys().keys;

test("api keys sort by name both ways and and keep never-used last", () => {
  assert.deepEqual(sortRows(keys, KEY_COLUMNS, { id: "name", dir: "asc" }).map((k) => k.prefix), ["clk_7f3a", "clk_19bd"]);
  assert.deepEqual(sortRows(keys, KEY_COLUMNS, { id: "name", dir: "desc" }).map((k) => k.prefix), ["clk_19bd", "clk_7f3a"]);
  assert.equal(sortRows(keys, KEY_COLUMNS, { id: "last_used", dir: "desc" }).at(-1)!.prefix, "clk_19bd"); // never used goes last
});

test("api keys filter by status word and search scopes", () => {
  assert.deepEqual(filterRows(keys, KEY_COLUMNS, "", { status: "Revoked" }).map((k) => k.prefix), ["clk_19bd"]);
  assert.deepEqual(filterRows(keys, KEY_COLUMNS, "ingest", {}).map((k) => k.prefix), ["clk_7f3a"]);
});

test("api keys CSV is what is shown, without the actions column", () => {
  const csv = toCsv(filterRows(keys, KEY_COLUMNS, "", { status: "Active" }), KEY_COLUMNS).split("\r\n");
  assert.equal(csv[0], "Name,Prefix,Scopes,Last used,Status");
  assert.equal(csv.length, 3);
  assert.match(csv[1], /Active$/);
});
