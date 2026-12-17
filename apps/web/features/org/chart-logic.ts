/** Pure rules of the org chart view (brief 247): tidy-tree layout, the move plan and drop check, dotted lines, search.
 *  223's cycle rule stays the source of truth (canMove here mirrors would_cycle); the server re-checks every write. */
import { canMove, personName } from "./logic";
import type { Department, LinkRef, PositionView } from "./types";

export const BOX_W = 208;
export const BOX_H = 76;
export const GAP_X = 24;
export const GAP_Y = 44;
/** A manager's reports wrap into rows of at most this many. */
export const WRAP = 6;
export const UNDO_MS = 10 * 60 * 1000;
/** A dotted line to a manager or branch is an "area" link whose target is `position:<id>`. */
export const POSITION_PREFIX = "position:";

export type Box = { x: number; y: number; w: number; h: number };
export type Edge = { from: string; to: string; path: string };
export type Layout = { nodes: Map<string, Box>; edges: Edge[]; width: number; height: number };

type T = { p: PositionView; kids: T[]; w: number; h: number; rows: T[][]; rowW: number[]; rowH: number[] };

const order = (a: PositionView, b: PositionView) =>
  a.title.localeCompare(b.title) || (a.name ?? "").localeCompare(b.name ?? "") || a.id.localeCompare(b.id);

function trees(positions: PositionView[], closed: ReadonlySet<string>): T[] {
  const byId = new Map(positions.map((p) => [p.id, p]));
  const kids = new Map<string | null, PositionView[]>();
  for (const p of positions) {
    const up = p.reports_to_position_id && byId.has(p.reports_to_position_id) ? p.reports_to_position_id : null;
    kids.set(up, [...(kids.get(up) ?? []), p]);
  }
  const seen = new Set<string>();
  const build = (p: PositionView): T => {
    seen.add(p.id);
    const below = closed.has(p.id) ? [] : (kids.get(p.id) ?? []).filter((c) => !seen.has(c.id)).sort(order).map(build);
    return { p, kids: below, w: 0, h: 0, rows: [], rowW: [], rowH: [] };
  };
  return (kids.get(null) ?? []).sort(order).map(build);
}

function measure(t: T): void {
  t.kids.forEach(measure);
  t.rows = [];
  for (let i = 0; i < t.kids.length; i += WRAP) t.rows.push(t.kids.slice(i, i + WRAP));
  t.rowW = t.rows.map((r) => r.reduce((s, c) => s + c.w, 0) + GAP_X * (r.length - 1));
  t.rowH = t.rows.map((r) => Math.max(...r.map((c) => c.h)));
  t.w = Math.max(BOX_W, ...t.rowW);
  t.h = BOX_H + t.rowH.reduce((s, h) => s + GAP_Y + h, 0);
}

/** Top-down tidy tree: each branch owns a bounding box, so nothing overlaps; a manager is centred over their reports and
 *  a level wider than WRAP wraps into rows. The order depends on titles and names only, not on the order of the input. */
export function layoutChart(positions: PositionView[], closed: ReadonlySet<string>): Layout {
  const roots = trees(positions, closed);
  const top: T = { p: null as unknown as PositionView, kids: roots, w: 0, h: 0, rows: [], rowW: [], rowH: [] };
  measure(top);
  const nodes = new Map<string, Box>();
  const edges: Edge[] = [];

  const place = (t: T, x: number, y: number, virtual: boolean) => {
    const trunk = x + (t.w - Math.max(...t.rowW, 0)) / 2 - GAP_X / 2;
    let rowTop = y + (virtual ? 0 : BOX_H + GAP_Y);
    const placed: { id: string; row: number; top: number }[] = [];
    t.rows.forEach((row, r) => {
      let rx = x + (t.w - t.rowW[r]) / 2;
      for (const c of row) { place(c, rx, rowTop, false); placed.push({ id: c.p.id, row: r, top: rowTop }); rx += c.w + GAP_X; }
      rowTop += t.rowH[r] + GAP_Y;
    });
    if (virtual) return;
    // centred over the first row of reports, kept inside this branch's own box so nothing can overlap
    const first = placed.filter((c) => c.row === 0).map((c) => nodes.get(c.id) as Box);
    const centre = first.length ? (Math.min(...first.map((b) => b.x)) + Math.max(...first.map((b) => b.x + b.w))) / 2 : x + t.w / 2;
    const px = Math.min(Math.max(centre - BOX_W / 2, x), x + t.w - BOX_W);
    nodes.set(t.p.id, { x: px, y, w: BOX_W, h: BOX_H });
    const mid = px + BOX_W / 2, from = y + BOX_H;
    for (const c of placed) {
      const box = nodes.get(c.id) as Box, cx = box.x + box.w / 2, bus = c.top - GAP_Y / 2;
      const via = c.row === 0 ? "" : ` L ${trunk} ${from + GAP_Y / 2} L ${trunk} ${bus}`;
      edges.push({ from: t.p.id, to: c.id, path: `M ${mid} ${from} L ${mid} ${from + GAP_Y / 2}${via} L ${cx} ${bus} L ${cx} ${c.top}` });
    }
  };
  place(top, 0, 0, true);
  return { nodes, edges, width: Math.max(top.w, BOX_W), height: Math.max(top.h, BOX_H) };
}

/** Position id -> how many positions sit anywhere under it. */
export function subtreeCounts(positions: PositionView[]): Map<string, number> {
  const kids = new Map<string, string[]>();
  for (const p of positions) if (p.reports_to_position_id) kids.set(p.reports_to_position_id, [...(kids.get(p.reports_to_position_id) ?? []), p.id]);
  const out = new Map<string, number>();
  const count = (id: string, seen: Set<string>): number => {
    if (seen.has(id)) return 0;
    seen.add(id);
    return (kids.get(id) ?? []).reduce((s, k) => s + 1 + count(k, seen), 0);
  };
  for (const p of positions) out.set(p.id, count(p.id, new Set()));
  return out;
}

export function descendantsOf(positions: PositionView[], id: string): PositionView[] {
  const out: PositionView[] = [];
  const seen = new Set([id]);
  const queue = [id];
  for (const n of queue) {
    for (const p of positions) {
      if (p.reports_to_position_id === n && !seen.has(p.id)) { seen.add(p.id); out.push(p); queue.push(p.id); }
    }
  }
  return out;
}

/** From the top of the chart down to the person. Empty when the id is unknown. */
export function chainOf(positions: PositionView[], id: string): PositionView[] {
  const byId = new Map(positions.map((p) => [p.id, p]));
  const out: PositionView[] = [];
  for (let p = byId.get(id); p && !out.includes(p); p = p.reports_to_position_id ? byId.get(p.reports_to_position_id) : undefined) out.unshift(p);
  return out;
}

const label = (p: PositionView | undefined): string => (p ? (p.user_id ? personName(p) : `${p.title} (vacant)`) : "the top");

export type DropVerdict = { ok: boolean; reason?: string };

/** Can this position be dropped onto that manager? Refuses itself, its own branch, and where it already is. */
export function dropVerdict(positions: PositionView[], id: string, to: string | null): DropVerdict {
  const me = positions.find((p) => p.id === id);
  if (!me) return { ok: false, reason: "That position no longer exists." };
  if (to === id) return { ok: false, reason: "A person cannot report to themselves." };
  if (!canMove(positions, id, to)) return { ok: false, reason: "That is their own branch. It would make a reporting loop." };
  if ((me.reports_to_position_id ?? null) === to) return { ok: false, reason: `${label(me)} already reports there.` };
  return { ok: true };
}

export type MovePlan = { ok: boolean; reason?: string; sentence: string; moving: PositionView[]; chain: PositionView[]; from: string; to: string };

export function movePlan(positions: PositionView[], id: string, to: string | null): MovePlan {
  const byId = new Map(positions.map((p) => [p.id, p]));
  const me = byId.get(id);
  const verdict = dropVerdict(positions, id, to);
  const from = label(me?.reports_to_position_id ? byId.get(me.reports_to_position_id) : undefined);
  const dest = label(to ? byId.get(to) : undefined);
  const under = me ? descendantsOf(positions, id) : [];
  const chain = to ? chainOf(positions, to) : [];
  const base = { moving: me ? [me, ...under] : [], chain, from, to: dest };
  if (!me || !verdict.ok) {
    const reason = verdict.reason ?? "That position no longer exists.";
    return { ...base, ok: false, reason, sentence: reason };
  }
  const n = under.length;
  const who = n === 0 ? `${label(me)} moves` : `${label(me)} and ${n} report${n === 1 ? "" : "s"} move`;
  return { ...base, ok: true, sentence: `${who} from ${from} to ${dest}.` };
}

/** People whose name, title or department matches, best first (name starts, then word starts, then anywhere). */
export function searchPositions(positions: PositionView[], departments: Department[], query: string): PositionView[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const dept = new Map(departments.map((d) => [d.id, d.name.toLowerCase()]));
  const rank = (p: PositionView): number => {
    const name = (p.user_id ? personName(p) : "").toLowerCase(), title = p.title.toLowerCase(), d = dept.get(p.department_id ?? "") ?? "";
    if (name.startsWith(q)) return 0;
    if ([name, title].some((s) => s.split(/\s+/).some((w) => w.startsWith(q)))) return 1;
    return [name, title, d].some((s) => s.includes(q)) ? 2 : 9;
  };
  return positions.map((p) => [p, rank(p)] as const).filter(([, r]) => r < 9)
    .sort((a, b) => a[1] - b[1] || order(a[0], b[0])).map(([p]) => p);
}

export const dottedKey = (l: Pick<LinkRef, "kind" | "target_id">) => `${l.kind}:${l.target_id}`;
export const positionTarget = (id: string) => ({ kind: "area", target_id: `${POSITION_PREFIX}${id}` });

export function addDottedTo(items: LinkRef[], ref: { kind: string; target_id: string }, name: string): LinkRef[] {
  return items.some((i) => dottedKey(i) === dottedKey(ref)) ? items : [...items, { ...ref, label: name }];
}

export function removeDottedFrom(items: LinkRef[], kind: string, targetId: string): LinkRef[] {
  return items.filter((i) => !(i.kind === kind && i.target_id === targetId));
}

export const undoOpen = (movedAt: number, now: number): boolean => now - movedAt < UNDO_MS;

export type PlanView = { ok: boolean; reason: string | null; sentence: string; moving: { id: string; name: string }[]; chain: { id: string; name: string }[] };

/** The same shape the server's move-preview answers with, from the pure plan (the offline demo and the first paint). */
export function planView(plan: MovePlan): PlanView {
  const named = (p: PositionView) => ({ id: p.id, name: label(p) });
  return { ok: plan.ok, reason: plan.reason ?? null, sentence: plan.sentence, moving: plan.moving.map(named), chain: plan.chain.map(named) };
}

/** A department's colour chip: a fixed hue per key, so a department looks the same on every screen. */
const HUES: Record<string, number> = {
  plant_leadership: 262, production: 205, maintenance: 28, quality: 150, controls: 330, process_engineering: 185,
  continuous_improvement: 95, npi: 8,
};
export const deptHue = (key: string | undefined): number => (key ? HUES[key] ?? 220 : 220);
