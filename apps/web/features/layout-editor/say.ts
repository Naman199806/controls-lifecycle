/** Brief 350: what a screen reader is told: what was picked, where it moved, and what it now lines up with. */
import { gapsAround, lineUps } from "./guides";
import { bounds, itemSize } from "./logic";
import type { Drawing, Item, Point } from "./types";
import { formatLength, type Unit } from "./units";

export const nameOf = (i: Item) => i.label || `${i.kind} ${i.id.slice(0, 4)}`;
const count = (n: number) => `${n} item${n === 1 ? "" : "s"}`;
const who = (items: Item[]) => (items.length === 1 ? nameOf(items[0]) : count(items.length));
const NAMES = 6;

export function sayPicked(d: Drawing, ids: readonly string[]): string {
  const link = ids.length === 1 ? d.links.find((l) => l.id === ids[0]) : undefined;
  if (link) {
    const end = (id: string) => { const i = d.items.find((x) => x.id === id); return i ? nameOf(i) : "?"; };
    return `Picked the belt from ${end(link.from_item)} to ${end(link.to_item)}.`;
  }
  const chosen = d.items.filter((i) => ids.includes(i.id));
  if (!chosen.length) return "Nothing picked.";
  if (chosen.length === 1) return `Picked ${nameOf(chosen[0])}.${chosen[0].locked ? " It is locked." : ""}`;
  const more = chosen.length - NAMES;
  return `Picked ${count(chosen.length)}: ${chosen.slice(0, NAMES).map(nameOf).join(", ")}${more > 0 ? ` and ${more} more` : ""}.`;
}

function sayMove(after: Drawing, moved: Item[], step: Point, unit: Unit): string {
  const way = [
    step[0] ? `${formatLength(Math.abs(step[0]), unit)} ${step[0] > 0 ? "right" : "left"}` : "",
    step[1] ? `${formatLength(Math.abs(step[1]), unit)} ${step[1] > 0 ? "down" : "up"}` : "",
  ].filter(Boolean).join(" and ");
  const ids = new Set(moved.map((i) => i.id));
  const others = after.items.filter((i) => !ids.has(i.id) && i.kind !== "zone" && i.kind !== "label")
    .map((i) => ({ ...bounds(i.footprint), name: nameOf(i) }));
  const box = bounds(moved.flatMap((i) => i.footprint));
  const sides = { left: "on the left", right: "on the right", above: "above", below: "below" };
  const gaps = gapsAround(box, others).sort((a, b) => a.mm - b.mm).slice(0, 1)
    .map((g) => `${formatLength(g.mm, unit)} to ${others[g.other].name} ${sides[g.side]}`);
  return [`${who(moved)} moved ${way}`, ...lineUps(box, others), ...gaps].join(". ") + ".";
}

/** One change to the drawing, in words; nothing when nothing about an item changed. */
export function sayChange(before: Drawing, after: Drawing, unit: Unit): string {
  const old = new Map(before.items.map((i) => [i.id, i]));
  const now = new Set(after.items.map((i) => i.id));
  // Belts follow (brief 351): what they do is said only when nothing else happened.
  const belts = new Set([...before.links, ...after.links].flatMap((l) => (l.belt ? [l.belt.item_id] : [])));
  const first = (all: Item[]) => { const others = all.filter((i) => !belts.has(i.id)); return others.length ? others : all; };
  const gone = first(before.items.filter((i) => !now.has(i.id)));
  if (gone.length) return `${who(gone)} removed.`;
  const added = first(after.items.filter((i) => !old.has(i.id)));
  if (added.length) return `${who(added)} added.`;
  const changed = first(after.items.filter((i) => i !== old.get(i.id)));
  if (!changed.length) return "";
  const locks = changed.filter((i) => !!i.locked !== !!old.get(i.id)!.locked);
  if (locks.length) return `${who(locks)} ${locks[0].locked ? "locked" : "unlocked"}.`;
  if (changed.some((i) => i.rotation_deg !== old.get(i.id)!.rotation_deg)) {
    return changed.length === 1 ? `${nameOf(changed[0])} turned to ${changed[0].rotation_deg} degrees.` : `${count(changed.length)} turned.`;
  }
  const sized = changed.filter((i) => {
    const a = itemSize(old.get(i.id)!), b = itemSize(i);
    return a.w !== b.w || a.d !== b.d;
  });
  if (sized.length) {
    const { w, d } = itemSize(sized[0]);
    return `${nameOf(sized[0])} is now ${formatLength(w, unit)} by ${formatLength(d, unit)}.`;
  }
  const steps = changed.map((i): Point => {
    const a = bounds(old.get(i.id)!.footprint), b = bounds(i.footprint);
    return [Math.round(b.x - a.x), Math.round(b.y - a.y)];
  });
  if (!steps.some(([x, y]) => x || y)) return "";
  if (steps.some(([x, y]) => x !== steps[0][0] || y !== steps[0][1])) return `${who(changed)} moved.`;
  return sayMove(after, changed, steps[0], unit);
}

export function sayCopy(copied: number, machines: readonly string[]): string {
  const done = copied ? `Copied ${count(copied)}. ` : "";
  if (!machines.length) return done.trim();
  const which = machines.length === 1 ? `${machines[0]} was` : `${machines.length} machines were`;
  const help = copied ? "" : " Copy works for walls, conveyors, zones and labels.";
  return `${done}A machine is on the floor once, so ${which} not copied.${help}`;
}
