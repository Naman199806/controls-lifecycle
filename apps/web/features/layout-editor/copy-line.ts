/**
 * Brief 352: start from a sister line's layout. Machines are matched by name, for a person to check; what stands on the
 * floor and the links between the copied items come along. A size from another machine is never passed off as measured.
 * Pure.
 */
import type { Drawing, Item } from "./types";

export interface Named { id: string; name: string }

const exact = (name: string) => name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
/** "Filler 2" and "Line 1 Filler" name the filler. */
const loose = (name: string) => exact(name).replace(/\bline \p{N}+\b/gu, "").replace(/(^| )\p{N}+(?= |$)/gu, "").trim();

/** For each machine of the other line, this line's machine of the same name, or "" for none. Each is used once. */
export function matchMachines(from: readonly Named[], to: readonly Named[]): Record<string, string> {
  const out: Record<string, string> = Object.fromEntries(from.map((m) => [m.id, ""]));
  const taken = new Set<string>();
  for (const key of [exact, loose]) {
    const group = (list: readonly Named[]) => {
      const by = new Map<string, string[]>();
      for (const m of list) by.set(key(m.name), [...(by.get(key(m.name)) ?? []), m.id]);
      return by;
    };
    const theirs = group(from.filter((m) => !out[m.id])), ours = group(to.filter((m) => !taken.has(m.id)));
    for (const [name, ids] of theirs) {
      const hit = ours.get(name);
      if (!name || ids.length !== 1 || hit?.length !== 1) continue;
      out[ids[0]] = hit[0];
      taken.add(hit[0]);
    }
  }
  return out;
}

export interface CopyOptions {
  line: string;
  /** Maker and model of the other line's machines, to tell a same-model size from a mere copy. */
  models: ReadonlyMap<string, string>;
  newId: () => string;
}

/** This line's drawing made from `source`. The floor plan behind stays this line's own. */
export function copyLayout(mine: Drawing, source: Drawing, match: Readonly<Record<string, string>>,
  machines: ReadonlyArray<Named & { model: string }>, { line, models, newId }: CopyOptions): Drawing {
  const byId = new Map(machines.map((m) => [m.id, m]));
  const newIds = new Map<string, string>();
  const items = source.items.flatMap((i): Item[] => {
    const to = i.machine_id ? byId.get(match[i.machine_id] ?? "") : undefined;
    if (i.kind === "machine" && !to) return [];
    const id = newId();
    newIds.set(i.id, id);
    if (!to) return [{ ...i, id, machine_id: null }];
    const model = models.get(i.machine_id!)?.toLowerCase();
    const same = !!model && model === to.model.toLowerCase() && !!i.size_source && i.size_source !== "guess";
    return [{
      ...i, id, machine_id: to.id, label: to.name, size_source: same ? "same_model" : "guess",
      size_note: `Copied from ${line}${same ? ", same model" : ": check it"}`.slice(0, 200),
    }];
  });
  const links = source.links.flatMap((l) => {
    const from = newIds.get(l.from_item), to = newIds.get(l.to_item);
    const belt = l.belt && newIds.has(l.belt.item_id) ? { ...l.belt, item_id: newIds.get(l.belt.item_id)! } : null;
    return from && to ? [{ ...l, ...(l.belt && { belt }), id: newId(), from_item: from, to_item: to }] : [];
  });
  return { ...mine, width_mm: source.width_mm, depth_mm: source.depth_mm, items, links };
}
