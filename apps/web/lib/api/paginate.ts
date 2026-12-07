import type { Page } from "../types";

type Getter = <T>(path: string, o: { query: Record<string, string | number | undefined> }) => Promise<T>;

/** Follows next_cursor until the list is complete (capped so a bad cursor cannot loop forever). */
export async function fetchAll<T>(get: Getter, path: string, limit = 200, maxPages = 50): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < maxPages; i++) {
    const page = await get<Page<T>>(path, { query: { limit, cursor } });
    out.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return out;
}
