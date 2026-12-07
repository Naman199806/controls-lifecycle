import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchAll } from "./paginate";

test("follows next_cursor across pages", async () => {
  const pages: Record<string, { items: number[]; next_cursor?: string | null }> = {
    "": { items: [1, 2], next_cursor: "c2" }, c2: { items: [3], next_cursor: null },
  };
  const seen: (string | undefined)[] = [];
  const get = (async (_p: string, o: { query: Record<string, string | number | undefined> }) => {
    seen.push(o.query.cursor as string | undefined);
    return pages[(o.query.cursor as string) ?? ""];
  }) as Parameters<typeof fetchAll>[0];
  assert.deepEqual(await fetchAll<number>(get, "/x"), [1, 2, 3]);
  assert.deepEqual(seen, [undefined, "c2"]);
});

test("stops at maxPages when a cursor never ends", async () => {
  const get = (async () => ({ items: [0], next_cursor: "again" })) as Parameters<typeof fetchAll>[0];
  assert.equal((await fetchAll<number>(get, "/x", 10, 3)).length, 3);
});
