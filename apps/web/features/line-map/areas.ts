/** Pure: the order product flows through a line, and the named areas a long line is split into (brief 340). The
 *  suggestion is a fixed rule from the product links and the distance on the layout; the line owner approves it. */
import { bounds } from "./geometry";
import type { Layout } from "./types";

export interface Area { id: string; name: string; machine_ids: string[] }

/** A line this long or shorter needs no areas. */
export const AREAS_ABOVE = 12;
const PER_AREA = 10;
const MAX_AREAS = 24;
/** How far from the even share a cut may move to land on a break or a long gap. */
const REACH = 3;
const MIN_AREA = 4;

type Drawn = Pick<Layout, "items" | "links">;

/** Each drawn machine's next machines along the product links, passing through conveyors and other items between. */
function successors(layout: Drawn): Map<string, string[]> {
  const items = new Map(layout.items.map((i) => [i.id, i]));
  const out = new Map<string, string[]>();
  for (const link of layout.links) {
    if (link.kind !== "product") continue;
    out.set(link.from_item, [...(out.get(link.from_item) ?? []), link.to_item]);
  }
  const next = new Map<string, string[]>();
  for (const item of layout.items) {
    if (item.kind !== "machine" || !item.machine_id) continue;
    const found: string[] = [], seen = new Set([item.id]), queue = [...(out.get(item.id) ?? [])];
    while (queue.length) {
      const id = queue.shift()!;
      if (seen.has(id)) continue;
      seen.add(id);
      const to = items.get(id);
      if (to?.kind === "machine" && to.machine_id) found.push(to.machine_id);
      else queue.push(...(out.get(id) ?? []));
    }
    next.set(item.machine_id, found);
  }
  return next;
}

/** Where each machine stands: the middle of its footprint, in mm. */
function centres(layout: Drawn): Map<string, [number, number]> {
  return new Map(layout.items.flatMap((i) => {
    if (i.kind !== "machine" || !i.machine_id) return [];
    const b = bounds(i.footprint);
    return [[i.machine_id, [b.x + b.w / 2, b.y + b.h / 2] as [number, number]] as const];
  }));
}

/** Machine ids in product-flow order: along the links (a branch is finished before the next one starts); machines no
 *  link touches come after, and a line with no links at all is read left to right, then top to bottom. */
export function flowOrder(layout: Drawn): string[] {
  const at = centres(layout), next = successors(layout);
  const byPlace = (a: string, b: string) => at.get(a)![0] - at.get(b)![0] || at.get(a)![1] - at.get(b)![1];
  const waiting = new Map([...at.keys()].map((id) => [id, 0]));
  for (const list of next.values()) for (const id of list) waiting.set(id, waiting.get(id)! + 1);
  // Read before the walk below counts `waiting` down.
  const linked = new Set([...at.keys()].filter((id) => (next.get(id)?.length ?? 0) > 0 || waiting.get(id)! > 0));
  const left = new Set([...linked].sort(byPlace));
  const order: string[] = [];
  const ready = [...left].filter((id) => waiting.get(id) === 0).reverse();
  while (left.size) {
    const id = ready.pop() ?? [...left][0]; // a loop: start it at its first machine on the drawing
    if (!left.delete(id)) continue;
    order.push(id);
    for (const to of [...(next.get(id) ?? [])].sort(byPlace).reverse()) {
      waiting.set(to, waiting.get(to)! - 1);
      if (waiting.get(to) === 0 && left.has(to)) ready.push(to);
    }
  }
  return [...order, ...[...at.keys()].filter((id) => !linked.has(id)).sort(byPlace)];
}

/** The rule: about ten machines to an area, in flow order; each cut moves up to three places to the biggest break (no
 *  product link) or longest gap between neighbours. None for a line of 12 machines or fewer. */
export function suggestAreas(layout: Drawn, order: ReadonlyArray<string> = flowOrder(layout)): Area[] {
  const n = order.length;
  if (n <= AREAS_ABOVE) return [];
  const at = centres(layout), next = successors(layout);
  const gap = (i: number) => {
    const a = at.get(order[i - 1]), b = at.get(order[i]);
    return a && b && next.get(order[i - 1])?.includes(order[i]) ? Math.hypot(b[0] - a[0], b[1] - a[1]) : Infinity;
  };
  const count = Math.min(MAX_AREAS, Math.max(2, Math.round(n / PER_AREA)));
  const cuts = [0];
  for (let j = 1; j < count; j++) {
    const ideal = Math.round((j * n) / count);
    const from = Math.max(cuts[j - 1] + MIN_AREA, ideal - REACH), to = Math.min(n - MIN_AREA, ideal + REACH);
    let best = Math.min(Math.max(ideal, from), n - MIN_AREA), size = -1;
    for (let i = from; i <= to; i++) {
      const g = gap(i);
      if (g > size || (g === size && Math.abs(i - ideal) < Math.abs(best - ideal))) { best = i; size = g; }
    }
    cuts.push(best);
  }
  return cuts.map((from, i) => ({ id: `a${i + 1}`, name: `Area ${i + 1}`, machine_ids: order.slice(from, cuts[i + 1] ?? n) }));
}

/** Approved areas against today's line: a machine added since joins the area of the one before it (the first ones the
 *  area after), removed machines and emptied areas drop out, and areas stand in flow order. */
export function resolveAreas(order: ReadonlyArray<string>, saved: ReadonlyArray<Area>): Area[] {
  if (order.length <= AREAS_ABOVE || saved.length === 0) return [];
  const home = new Map(saved.flatMap((a) => a.machine_ids.map((id) => [id, a.id] as const)));
  let current = order.map((id) => home.get(id)).find(Boolean);
  if (!current) return [];
  const members = new Map<string, string[]>();
  for (const id of order) {
    current = home.get(id) ?? current;
    members.set(current!, [...(members.get(current!) ?? []), id]);
  }
  const names = new Map(saved.map((a) => [a.id, a.name]));
  return [...members].map(([id, machine_ids]) => ({ id, name: names.get(id)!, machine_ids }));
}
