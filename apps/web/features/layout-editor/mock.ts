/**
 * Sample data for the offline build (no API configured): an invented drawing of the line's machines in flow order, with
 * versions kept for the browser session. Its checks are the editor's own stopping
 * checks (bounds, and machine boxes on top of each other); signed in, the server's rules decide.
 */
import { addLink, addShape, emptyDrawing, liveChecks, placeMachine, type MachineRef } from "./logic";
import type { Drawing, Issue, Layout, Review, Saved, Version } from "./types";

export function sampleDrawing(machines: readonly MachineRef[]): Drawing {
  let n = 0;
  const id = () => `5a3b1e00-0000-4000-8000-${String(++n).padStart(12, "0")}`;
  const width = Math.max(30_000, machines.length * 5000 + 3000);
  let d: Drawing = { ...emptyDrawing(width), note: "Sample data (invented plant)" };
  d = addShape(d, id(), "zone", [1000, 2500], [width - 1000, 9500], 100);
  for (const [i, m] of machines.entries()) d = placeMachine(d, id(), m, [2000 + i * 5000, 4500]);
  const placed = d.items.filter((i) => i.kind === "machine");
  for (let i = 1; i < placed.length; i++) {
    d = addShape(d, id(), "conveyor", [4000 + (i - 1) * 5000, 5500], [2000 + i * 5000, 5500], 100);
    d = addLink(d, id(), placed[i - 1].id, placed[i].id);
  }
  return d;
}

/** A small stand-in for the server's rules: the checks that stop publishing, run by the editor's own rules. */
export function sampleIssues(d: Drawing): Issue[] {
  return liveChecks(d, []).filter((c) => c.blocks).map(({ code, message, item_ids }) => ({ code, message, item_ids, source: "Sample check" }));
}

interface Stored { name?: string; version_note?: string; version: number; revision?: number; status: "draft" | "published"; drawing: Drawing; restored_from: number | null; at: string; publishedAt: string | null; order: number }
const memory = new Map<string, Stored[]>();
const key = (lineId: string) => `cl.mock-layout.${lineId}`;

function load(lineId: string): Stored[] {
  const hit = memory.get(lineId);
  if (hit) return hit;
  try {
    const raw = typeof window === "undefined" ? null : window.sessionStorage.getItem(key(lineId));
    if (raw) { const all = JSON.parse(raw) as Stored[]; memory.set(lineId, all); return all; }
  } catch {}
  return [];
}

function store(lineId: string, all: Stored[]) {
  memory.set(lineId, all);
  try { if (typeof window !== "undefined") window.sessionStorage.setItem(key(lineId), JSON.stringify(all)); } catch {}
}

const currentOf = (all: Stored[]) => all.filter((v) => v.status === "published").sort((a, b) => b.order - a.order)[0]?.version;

function info(all: Stored[], v: Stored): Version {
  return {
    version: v.version, status: v.status, current: currentOf(all) === v.version, note: v.drawing.note, restored_from: v.restored_from,
    created_by: null, created_at: v.at, revision: v.revision ?? 1, created_by_name: "Sample user", published_by: null, published_at: v.publishedAt,
    name: v.name ?? "", version_note: v.version_note ?? "", published_by_name: v.publishedAt ? "Sample user" : null,
  };
}

function saved(all: Stored[], v: Stored): Saved {
  const d = v.drawing;
  const layout: Layout = { ...info(all, v), ...d, items: d.items.map((i) => ({ ...i, locked: !!i.locked, machine_name: null })) };
  return { layout, issues: sampleIssues(d) };
}

function find(all: Stored[], version: number): Stored {
  const v = all.find((x) => x.version === version);
  if (!v) throw new Error(`Layout version ${version} not found`);
  return v;
}

function add(lineId: string, drawing: Drawing, restored_from: number | null): Saved {
  const all = load(lineId);
  const v: Stored = { version: all.length + 1, status: "draft", drawing, restored_from, at: new Date().toISOString(), publishedAt: null, order: 0 };
  const next = [...all, v];
  store(lineId, next);
  return saved(next, v);
}

const reviewKey = (lineId: string) => `cl.mock-layout-review.${lineId}`;
const reviews = new Map<string, Review | null>();
function readReview(lineId: string): Review | null {
  if (reviews.has(lineId)) return reviews.get(lineId)!;
  try {
    const raw = typeof window === "undefined" ? null : window.sessionStorage.getItem(reviewKey(lineId));
    return raw ? (JSON.parse(raw) as Review) : null;
  } catch { return null; }
}
function keepReview(lineId: string, r: Review | null) {
  reviews.set(lineId, r);
  try { if (typeof window !== "undefined") window.sessionStorage.setItem(reviewKey(lineId), JSON.stringify(r)); } catch {}
}

const clash = () => Object.assign(new Error("This draft was changed somewhere else since you opened it"), { status: 409, code: "STORE_DRAFT_CHANGED" });

export const mockLayouts = {
  versions(lineId: string, machines: readonly MachineRef[], drawing?: Drawing): Version[] {
    let all = load(lineId);
    if (!all.length && machines.length) {
      const at = new Date().toISOString();
      all = [{ version: 1, status: "published", drawing: drawing ?? sampleDrawing(machines), restored_from: null, at, publishedAt: at, order: 1 }];
      store(lineId, all);
    }
    return [...all].reverse().map((v) => info(all, v));
  },
  get(lineId: string, version: number): Saved {
    const all = load(lineId);
    return saved(all, find(all, version));
  },
  save(lineId: string, drawing: Drawing, seen?: { version: number; revision: number }): Saved {
    const newest = load(lineId).at(-1);
    if (seen && (seen.version !== (newest?.version ?? 0) || seen.revision !== (newest ? (newest.revision ?? 1) : 0))) throw clash();
    return add(lineId, drawing, null);
  },
  update(lineId: string, version: number, drawing: Drawing, revision?: number): Saved {
    const all = load(lineId);
    const old = find(all, version);
    if (revision !== undefined && revision !== (old.revision ?? 1)) throw clash();
    if (old.status !== "draft" || version !== all.length) throw Object.assign(new Error("This version cannot be changed"), { status: 409 });
    const v: Stored = { ...old, drawing, revision: (old.revision ?? 1) + 1, at: new Date().toISOString() };
    const next = all.map((x) => (x.version === version ? v : x));
    store(lineId, next);
    return saved(next, v);
  },
  publish(lineId: string, version: number): Layout {
    const all = load(lineId);
    const order = Math.max(0, ...all.map((v) => v.order)) + 1;
    const next = all.map((v) => (v.version === version ? { ...v, status: "published" as const, publishedAt: new Date().toISOString(), order } : v));
    store(lineId, next);
    const waiting = readReview(lineId);
    if (waiting && waiting.version <= version) keepReview(lineId, null);
    return saved(next, find(next, version)).layout;
  },
  restore: (lineId: string, version: number): Saved => add(lineId, find(load(lineId), version).drawing, version),
  name(lineId: string, version: number, name: string, version_note: string): Version {
    const next = load(lineId).map((v) => (v.version === version ? { ...v, name: name.trim(), version_note: version_note.trim() } : v));
    store(lineId, next);
    return info(next, find(next, version));
  },
  review: (lineId: string): Review | null => readReview(lineId),
  requestReview(lineId: string, version: number, note: string): Review {
    const v = find(load(lineId), version);
    const r: Review = {
      id: `sample-review-${version}-${Date.now()}`, version, revision: v.revision ?? 1, status: "open", note, reply: "", routed_to: [],
      routed_to_names: ["Sample line owner"], requested_by: null, requested_by_name: "Sample user", requested_at: new Date().toISOString(),
      decided_by: null, decided_by_name: null, decided_at: null,
    };
    keepReview(lineId, r);
    return r;
  },
  sendBack(lineId: string, id: string, reply: string): Review {
    const r = readReview(lineId);
    if (!r || r.id !== id || r.status !== "open") throw Object.assign(new Error("That request is not waiting any more"), { status: 404 });
    const next: Review = { ...r, status: "sent_back", reply, decided_by_name: "Sample line owner", decided_at: new Date().toISOString() };
    keepReview(lineId, next);
    return next;
  },
};
