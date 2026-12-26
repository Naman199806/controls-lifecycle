/**
 * Brief 353: what changes between two drawings, in plain words. Fixed rules, no AI. Used by the publish list, the review
 * request and the two-versions view.
 */
import { flowOrder, resolveAreas, suggestAreas, type Area } from "../line-map/areas";
import { bounds, centre, itemSize } from "./logic";
import type { Drawing, Item, Link } from "./types";
import { formatLength, type Unit } from "./units";

/** Less than this is a wobble of the pointer, not a move. */
const MOVED_MM = 20;

export interface Change { id: string; text: string }
export interface Moved extends Change { from: Item; to: Item; mm: number }
export interface Comparison {
  changed: boolean;
  added: (Change & { item: Item })[];
  removed: (Change & { item: Item })[];
  moved: Moved[];
  /** Turned, resized or renamed. */
  altered: (Change & { item: Item })[];
  belts: (Change & { kind: "new" | "gone" | "changed" })[];
  areas: Change[];
  /** What else publishing changes. */
  touches: string[];
}

export const nameOf = (i: Item) => i.label || `${i.part ?? (i.kind === "zone" ? "area" : i.kind)} ${i.id.slice(0, 4)}`;
/** A machine is the same one wherever it was put back; everything else is the item with the same id. */
const keyOf = (i: Item) => (i.machine_id ? `m:${i.machine_id}` : i.id);
const beltItemIds = (d: Drawing) => new Set(d.links.flatMap((l) => (l.belt ? [l.belt.item_id] : [])));

function indexed(d: Drawing): Map<string, Item> {
  const belts = beltItemIds(d);
  return new Map(d.items.filter((i) => !belts.has(i.id)).map((i) => [keyOf(i), i]));
}

/** Links by what they join, so a belt taken away and pulled again is the same belt. */
function links(d: Drawing) {
  const items = new Map(d.items.map((i) => [i.id, i]));
  const out = new Map<string, { link: Link; from: Item; to: Item }>();
  for (const link of d.links) {
    const from = items.get(link.from_item), to = items.get(link.to_item);
    if (from && to) out.set(`${keyOf(from)}>${keyOf(to)}`, { link, from, to });
  }
  return out;
}

const linkState = (d: Drawing, l: Link) => JSON.stringify([
  l.kind, l.buffer_units, l.belt?.width_mm ?? null, l.belt?.corners ?? [], d.items.find((i) => i.id === l.belt?.item_id)?.height_mm ?? null,
]);

/** The map's rules read a saved layout; a drawing has all they look at. */
const drawn = (d: Drawing) => d as unknown as Parameters<typeof flowOrder>[0];

/** The areas the map would show: the approved ones against this drawing, else the suggestion. */
function areasOf(d: Drawing, approved: readonly Area[]): Area[] {
  const order = flowOrder(drawn(d));
  const kept = resolveAreas(order, approved);
  return kept.length ? kept : suggestAreas(drawn(d), order);
}

export function compare(before: Drawing, after: Drawing, { unit, approved = [] }: { unit: Unit; approved?: readonly Area[] }): Comparison {
  const was = indexed(before), now = indexed(after);
  const added = [...now].filter(([k]) => !was.has(k)).map(([, item]) => ({ id: item.id, item, text: `${nameOf(item)} added` }));
  const removed = [...was].filter(([k]) => !now.has(k)).map(([, item]) => ({ id: item.id, item, text: `${nameOf(item)} removed` }));
  const moved: Moved[] = [];
  const altered: Comparison["altered"] = [];
  for (const [k, to] of now) {
    const from = was.get(k);
    if (!from) continue;
    const a = centre(from.footprint), b = centre(to.footprint), mm = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (mm >= MOVED_MM) moved.push({ id: to.id, from, to, mm, text: `${nameOf(to)} moved ${formatLength(mm, unit)}` });
    const say = (text: string) => altered.push({ id: to.id, item: to, text });
    const turn = ((to.rotation_deg - from.rotation_deg) % 360 + 360) % 360;
    if (turn) say(`${nameOf(to)} turned ${turn}°`);
    const s = itemSize(from), t = itemSize(to);
    if (Math.abs(s.w - t.w) >= MOVED_MM || Math.abs(s.d - t.d) >= MOVED_MM || Math.abs(from.height_mm - to.height_mm) >= MOVED_MM) {
      say(`${nameOf(to)} is now ${formatLength(t.w, unit)} by ${formatLength(t.d, unit)}${from.height_mm !== to.height_mm ? `, ${formatLength(to.height_mm, unit)} high` : ""}`);
    }
    if (nameOf(from) !== nameOf(to)) say(`${nameOf(from)} is now called ${nameOf(to)}`);
  }

  const old = links(before), next = links(after);
  const title = (x: { from: Item; to: Item }) => `Belt ${nameOf(x.from)} to ${nameOf(x.to)}`;
  const belts: Comparison["belts"] = [
    ...[...next].filter(([k]) => !old.has(k)).map(([, x]) => ({ id: x.link.id, kind: "new" as const, text: `${title(x)} added` })),
    ...[...old].filter(([k]) => !next.has(k)).map(([, x]) => ({ id: x.link.id, kind: "gone" as const, text: `${title(x)} removed` })),
    ...[...next].filter(([k, x]) => old.has(k) && linkState(before, old.get(k)!.link) !== linkState(after, x.link))
      .map(([, x]) => ({ id: x.link.id, kind: "changed" as const, text: `${title(x)} changed` })),
  ];

  const machineNames = new Map([...before.items, ...after.items].flatMap((i) => (i.machine_id ? [[i.machine_id, nameOf(i)] as const] : [])));
  const areas: Change[] = [];
  const oldAreas = areasOf(before, approved), newAreas = areasOf(after, approved);
  for (const id of new Set([...oldAreas, ...newAreas].map((a) => a.id))) {
    const a = oldAreas.find((x) => x.id === id), b = newAreas.find((x) => x.id === id);
    if (!a) areas.push({ id, text: `${b!.name} is a new area` });
    else if (!b) areas.push({ id, text: `${a.name} is no longer an area` });
    else {
      const say = (ids: string[]) => ids.map((m) => machineNames.get(m) ?? "a machine").join(", ");
      const inn = b.machine_ids.filter((m) => !a.machine_ids.includes(m)), out = a.machine_ids.filter((m) => !b.machine_ids.includes(m));
      if (inn.length || out.length) areas.push({ id, text: `${b.name}: ${[inn.length && `${say(inn)} joins`, out.length && `${say(out)} leaves`].filter(Boolean).join("; ")}` });
    }
  }

  const changed = !!(added.length || removed.length || moved.length || altered.length || belts.length || areas.length
    || before.width_mm !== after.width_mm || before.depth_mm !== after.depth_mm);
  return { changed, added, removed, moved, altered, belts, areas, touches: changed ? touches(before, after, removed.map((r) => r.item), belts, approved) : [] };
}

function touches(before: Drawing, after: Drawing, removed: Item[], belts: Comparison["belts"], approved: readonly Area[]): string[] {
  const out: string[] = [];
  const machines = (d: Drawing) => d.items.flatMap((i) => (i.machine_id ? [i.machine_id] : [])).sort().join();
  const flow = (d: Drawing) => d.links.filter((l) => l.kind === "product").map((l) => {
    const id = (item: string) => d.items.find((i) => i.id === item)?.machine_id ?? item;
    return `${id(l.from_item)}>${id(l.to_item)}`;
  }).sort().join();
  if (machines(before) !== machines(after) || flow(before) !== flow(after)) out.push("The constraint is worked out again.");
  if (flowOrder(drawn(before)).join() !== flowOrder(drawn(after)).join()) out.push("The order of machines on the map and in the lists changes.");
  for (const area of approved) {
    const gone = removed.filter((i) => i.machine_id && area.machine_ids.includes(i.machine_id));
    if (gone.length) out.push(`The saved area ${area.name} points at ${gone.length === 1 ? "a machine" : `${gone.length} machines`} you removed (${gone.map(nameOf).join(", ")}).`);
  }
  if (removed.some((i) => i.machine_id)) out.push("A removed machine leaves the map; its records, tickets and history stay.");
  if (belts.length && !out.length) out.push("Belts are drawn differently on the map and in 3D.");
  out.push("The map and the 3D view change for everyone on this line.");
  return out;
}

/** Every change as one line, in the order the list shows them. */
export const summaryLines = (c: Comparison): string[] =>
  [...c.added, ...c.moved, ...c.removed, ...c.altered, ...c.belts, ...c.areas].map((x) => x.text);

/** A floor big enough for both, for drawing one over the other. */
export const bothBounds = (a: Drawing, b: Drawing) => {
  const all = [...a.items, ...b.items].flatMap((i) => i.footprint);
  const box = all.length ? bounds(all) : { x: 0, y: 0, w: 0, d: 0 };
  return { w: Math.max(a.width_mm, b.width_mm, box.x + box.w), d: Math.max(a.depth_mm, b.depth_mm, box.y + box.d) };
};
