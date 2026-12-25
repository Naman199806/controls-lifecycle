/** Brief 343: the order step, pure. A flat list: `next` follows the row above on the main line, `beside` stands side by
 *  side with it, `branch` starts or continues a side branch off it. The rule that draws it is the server's. */
import type { components } from "../../lib/api/schema";

export type Entry = Required<components["schemas"]["DraftOrderEntry"]>;
export type Place = Entry["place"];
export type Status = components["schemas"]["DraftStatusOut"];
export type DraftMachine = components["schemas"]["DraftMachineOut"];

export const PLACE_LABELS: Record<Place, string> = { next: "Next in line", beside: "Side by side", branch: "Side branch" };

/** An order the rule will take: the first row is on the line, and after a branch row nothing is "side by side". */
export function tidyOrder(order: Entry[]): Entry[] {
  let before: Place | null = null;
  return order.map((e, i) => {
    const place: Place = i === 0 ? "next" : e.place === "beside" && before === "branch" ? "branch" : e.place;
    before = place;
    return place === e.place ? e : { ...e, place };
  });
}

export function moveRow(order: Entry[], from: number, to: number): Entry[] {
  const at = Math.max(0, Math.min(to, order.length - 1));
  if (at === from || !order[from]) return order;
  const out = [...order];
  out.splice(at, 0, ...out.splice(from, 1));
  return tidyOrder(out);
}

export const setPlace = (order: Entry[], index: number, place: Place): Entry[] =>
  tidyOrder(order.map((e, i) => (i === index ? { ...e, place } : e)));

/** The machines on the main line that the row at `index` comes after: the last step (with its side by side). */
function stepBefore(order: Entry[], index: number): string[] {
  const group: string[] = [];
  for (let i = index - 1; i >= 0; i--) {
    if (order[i].place === "branch") continue;
    group.unshift(order[i].machine_id);
    if (order[i].place === "next") break;
  }
  return group;
}

export function describeRow(order: Entry[], index: number, name: (machineId: string) => string): string {
  if (index === 0) return "Start of the line";
  const e = order[index], above = order[index - 1];
  const main = stepBefore(order, index);
  if (e.place === "beside") return `Side by side with ${name(above.machine_id)}`;
  if (e.place === "branch") return above.place === "branch" ? `Side branch, after ${name(above.machine_id)}` : `Side branch off ${name(main[0])}`;
  return `After ${main.map(name).join(" and ")}`;
}

const m = (mm: number) => `${Math.round(mm / 100) / 10}`;
export const sizeText = (s: { width_mm: number; depth_mm: number; height_mm: number }) => `${m(s.width_mm)} × ${m(s.depth_mm)} m, ${m(s.height_mm)} m high`;
