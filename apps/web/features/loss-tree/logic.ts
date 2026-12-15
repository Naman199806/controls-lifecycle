/** Small pure helpers for the loss tree screens (brief 213). The rules themselves (roll-up, validation, re-roll-up) live on the
 *  server in store.loss_tree_rules; the screens only need to lay the tree out and stop an obviously wrong edit early. */
import type { BigLoss, NodeIn, TreeNode } from "./types";

export const MAX_DEPTH = 3;

export const BIG_LOSS_LABEL: Record<string, string> = {
  breakdowns: "Breakdowns", setup_changeover: "Setup and changeover", minor_stops: "Minor stops", speed_loss: "Speed loss",
  startup_rejects: "Startup rejects", production_rejects: "Production rejects", planned_stop: "Planned stops", unclassified: "Not classified",
};
export const BIG_LOSS_ORDER = ["breakdowns", "setup_changeover", "minor_stops", "speed_loss", "startup_rejects", "production_rejects", "planned_stop"] as const;

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft", in_review: "In review", changes_requested: "Changes requested", approved: "Approved, waiting for its date",
  published: "Published", rejected: "Rejected", withdrawn: "Withdrawn",
};

export const newId = (): string => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);

export type Row = NodeIn & { depth: number; leaf: boolean };

/** Rows in tree order (a parent, then its children), each with its depth and whether it is a leaf. */
export function rows(nodes: readonly NodeIn[]): Row[] {
  const kids = new Map<string | null, NodeIn[]>();
  for (const n of nodes) kids.set(n.parent_id ?? null, [...(kids.get(n.parent_id ?? null) ?? []), n]);
  const out: Row[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const n of kids.get(parent) ?? []) {
      out.push({ ...n, depth, leaf: !(kids.get(n.id)?.length) });
      walk(n.id, depth + 1);
    }
  };
  walk(null, 1);
  return out;
}

export const asInput = (n: TreeNode | NodeIn): NodeIn => ({ id: n.id, parent_id: n.parent_id ?? null, name: n.name, big_loss: n.big_loss ?? null, retired_into: n.retired_into ?? null });

/** Add a child under `parentId` (or a top-level reason). A parent gives up its own big loss: the leaves carry it. */
export function addChild(nodes: readonly NodeIn[], parentId: string | null, name: string, big: BigLoss | null, id = newId()): NodeIn[] {
  const parent = parentId ? nodes.find((n) => n.id === parentId) : null;
  const next = nodes.map((n) => (n.id === parentId ? { ...n, big_loss: null } : n));
  const inherit = big ?? (parent?.big_loss as BigLoss | null | undefined) ?? "minor_stops";
  return [...next, { id, parent_id: parentId, name: name.trim(), big_loss: inherit, retired_into: null }];
}

export const canAddChild = (rowsIn: readonly Row[], id: string): boolean => {
  const r = rowsIn.find((x) => x.id === id);
  return !!r && r.depth < MAX_DEPTH && !r.retired_into;
};

export const rename = (nodes: readonly NodeIn[], id: string, name: string): NodeIn[] => nodes.map((n) => (n.id === id ? { ...n, name: name.trim() } : n));
export const setBigLoss = (nodes: readonly NodeIn[], id: string, big: BigLoss): NodeIn[] => nodes.map((n) => (n.id === id ? { ...n, big_loss: big } : n));
/** Retiring is the only way out: history keeps the reason and counts under `into`. */
export const retire = (nodes: readonly NodeIn[], id: string, into: string | null): NodeIn[] => nodes.map((n) => (n.id === id ? { ...n, retired_into: into } : n));

export const pathOf = (nodes: readonly NodeIn[], id: string): string => {
  const by = new Map(nodes.map((n) => [n.id, n]));
  const out: string[] = [];
  for (let cur = by.get(id), i = 0; cur && i < 5; cur = cur.parent_id ? by.get(cur.parent_id) : undefined, i++) out.unshift(cur.name);
  return out.join(" › ");
};

export const sameNodes = (a: readonly NodeIn[], b: readonly NodeIn[]): boolean => JSON.stringify([...a].sort((x, y) => x.id.localeCompare(y.id))) === JSON.stringify([...b].sort((x, y) => x.id.localeCompare(y.id)));

export const minutesText = (m: number): string => (m >= 120 ? `${(m / 60).toFixed(1)} h` : `${Math.round(m)} min`);

export const TREE_CSV_EXAMPLE = "level 1,level 2,level 3,big loss\nBreakdown,Filler,Valve or seal failure,breakdowns\nMinor stop,Infeed,Jam at infeed,minor_stops\nPlanned,Breaks,Shift break,planned_stop\n";
export const MAP_CSV_EXAMPLE = "code,reason,machine\nF21,Minor stop > Infeed > Jam at infeed,Filler 2\n";
