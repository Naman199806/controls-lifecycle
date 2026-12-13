"use client";
/**
 * Where Racklore's own work orders live (brief 179). There is no work-order write API yet, so orders and each
 * person's view settings are kept in this browser (localStorage) and shown through one external-store hook, so the
 * list, the board, My work and a stop's "linked orders" all agree. Offline demo mode starts with synthetic orders.
 * Read-only toward the plant's CMMS: nothing here writes to it; the CSV export is the hand-off.
 */
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { applyBulk, dayOf, nextNumber, type Change, type Prefill, readFilters, readViews, addView } from "./orders-logic";
import { NO_FILTERS, type Filters, type Order, type OrderStatus, type Person, type Priority, type SavedView, type ViewMode } from "./orders-types";

const ORDERS_KEY = "racklore.workorders.v1";
const listeners = new Set<() => void>();

function read(key: string): string {
  try { return window.localStorage.getItem(key) ?? ""; } catch { return ""; }
}
function write(key: string, value: string) {
  try { window.localStorage.setItem(key, value); } catch { /* private mode: the change lives until reload */ memory.set(key, value); }
  listeners.forEach((f) => f());
}
const memory = new Map<string, string>();
const get = (key: string) => read(key) || memory.get(key) || "";

function subscribe(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb);
  return () => { listeners.delete(cb); window.removeEventListener("storage", cb); };
}

let seeded: string | null = null;
function seedRaw(): string {
  if (seeded === null) seeded = JSON.stringify(API_CONFIGURED ? [] : seedOrders(new Date()));
  return seeded;
}

export const TEAM: Person[] = [
  { id: "u-maria", name: "Maria Gomez" }, { id: "u-dev", name: "Dev Patel" }, { id: "u-sam", name: "Sam Okafor" },
];

/** The person in this browser. Orders are kept here, so "me" is one fixed id; names of others come from the crew list. */
export const ME: Person = { id: "me", name: "You" };
export const useMe = (): Person => ME;

/** Key for per-person settings (view mode, filters, saved views): the signed-in user when known. */
function usePrefId(): string {
  const { profile } = usePersona();
  return profile?.user_id ?? "local";
}

/** Everyone an order can be given to: the crew plus me. */
export function usePeople(): Person[] {
  const me = useMe();
  return useMemo(() => [me, ...TEAM.filter((p) => p.id !== me.id)], [me]);
}

export interface OrderApi {
  ready: boolean;
  orders: Order[];
  /** One change on a set of orders; every change records who and when. */
  act: (ids: string[], change: Change) => void;
  create: (o: NewOrder) => Order;
}

export interface NewOrder {
  title: string; machine_id: string | null; machine_name: string | null; line_id: string | null; line_name: string | null;
  priority: Priority; assignee: Person | null; due_on: string | null; prefill: Pick<Prefill, "source" | "fault_code" | "stop_minutes" | "cause" | "cause_source">;
  note?: string;
}

const uid = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`);

export function useOrders(): OrderApi {
  const me = useMe();
  const raw = useSyncExternalStore(subscribe, () => get(ORDERS_KEY) || seedRaw(), () => "");
  const orders = useMemo<Order[]>(() => {
    if (!raw) return [];
    try { const v = JSON.parse(raw); return Array.isArray(v) ? v : []; } catch { return []; }
  }, [raw]);
  const current = () => { try { const v = JSON.parse(get(ORDERS_KEY) || seedRaw()); return Array.isArray(v) ? (v as Order[]) : []; } catch { return []; } };
  const act = useCallback((ids: string[], change: Change) => {
    const at = new Date().toISOString();
    write(ORDERS_KEY, JSON.stringify(applyBulk(current(), new Set(ids), change, me, at, uid)));
  }, [me]);
  const create = useCallback((n: NewOrder) => {
    const all = current();
    const at = new Date().toISOString();
    const status: OrderStatus = n.assignee ? "assigned" : "open";
    const order: Order = {
      id: uid(), number: nextNumber(all), title: n.title.trim(), machine_id: n.machine_id, machine_name: n.machine_name,
      line_id: n.line_id, line_name: n.line_name, status, priority: n.priority, assignee: n.assignee, due_on: n.due_on,
      created_at: at, created_by: me, updated_at: at, source: n.prefill.source, fault_code: n.prefill.fault_code,
      stop_minutes: n.prefill.stop_minutes, cause: n.prefill.cause, cause_source: n.prefill.cause_source,
      activity: [{ id: uid(), at, by: me, text: n.prefill.source.kind === "manual" ? "Created" : `Created from ${n.prefill.source.label}` }],
    };
    if (n.note?.trim()) order.activity.push({ id: uid(), at, by: me, text: "Note", note: n.note.trim() });
    write(ORDERS_KEY, JSON.stringify([order, ...all]));
    return order;
  }, [me]);
  return { ready: raw !== "", orders, act, create };
}

/* ---------- per-person view settings ---------- */

export function useViewMode(): [ViewMode, (m: ViewMode) => void] {
  const key = `racklore.wo.mode.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  return [raw === "board" ? "board" : "list", (m) => write(key, m)];
}

/** The filters you last used, kept per person so they are still there tomorrow. */
export function useFilters(): [Filters, (f: Filters) => void] {
  const key = `racklore.wo.filters.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  const filters = useMemo(() => { try { return raw ? readFilters(JSON.parse(raw)) : NO_FILTERS; } catch { return NO_FILTERS; } }, [raw]);
  return [filters, (f) => write(key, JSON.stringify(f))];
}

export function useSavedViews(): { views: SavedView[]; save: (name: string, f: Filters) => void; remove: (id: string) => void } {
  const key = `racklore.wo.views.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  const views = useMemo(() => { try { return raw ? readViews(JSON.parse(raw)) : []; } catch { return []; } }, [raw]);
  return {
    views,
    save: (name, f) => write(key, JSON.stringify(addView(views, name, f, uid()))),
    remove: (id) => write(key, JSON.stringify(views.filter((v) => v.id !== id))),
  };
}

/* ---------- the plant's lines and machines (for filters and the create form) ---------- */

export interface Place { machine_id: string; machine: string; line_id: string; line: string }

export function usePlaces() {
  return useLoad<Place[]>(async () => {
    const plants = await listPlants();
    const lines = (await Promise.all(plants.slice(0, 5).map((p) => listLines(p.id).catch(() => [])))).flat().slice(0, 40);
    const out = await Promise.all(lines.map(async (l) => (await listMachines(l.id).catch(() => [])).map((m) => ({ machine_id: m.id, machine: m.name, line_id: l.id, line: l.name }))));
    return out.flat();
  }, []);
}

/* ---------- synthetic demo orders (offline only) ---------- */

function seedOrders(now: Date): Order[] {
  const day = (offset: number) => { const d = new Date(now); d.setDate(d.getDate() + offset); const p = (n: number) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; };
  const ago = (h: number) => new Date(now.getTime() - h * 3_600_000).toISOString();
  const boss: Person = { id: "u-lead", name: "Priya Raman" };
  const [maria, dev, sam] = TEAM;
  const mk = (n: number, title: string, mach: [string, string], line: [string, string], status: OrderStatus, priority: Priority,
    assignee: Person | null, due: number | null, hours: number, extra: Partial<Order> = {}): Order => ({
    id: `seed-${n}`, number: `RL-${String(n).padStart(4, "0")}`, title, machine_id: mach[0], machine_name: mach[1], line_id: line[0], line_name: line[1],
    status, priority, assignee, due_on: due === null ? null : day(due), created_at: ago(hours), created_by: boss, updated_at: ago(hours),
    source: { kind: "manual", id: null, label: "Created here", href: null }, fault_code: null, stop_minutes: null, cause: null, cause_source: null,
    activity: [{ id: `seed-${n}-a`, at: ago(hours), by: boss, text: "Created" }], ...extra,
  });
  const L1: [string, string] = ["line-a1", "Filler line 1"], L2: [string, string] = ["line-a2", "Packaging line 2"], L4: [string, string] = ["line-a4", "Utilities and tool crib"];
  return [
    mk(1, "Replace worn encoder cable on cap press", ["mach-press", "Cap press"], L1, "assigned", "high", ME, -2, 96),
    mk(2, "Filler ethernet bridge drops link on night shift", ["mach-filler", "Filler PLC cell"], L1, "in_progress", "urgent", ME, 0, 30, { fault_code: "COMMLOSS" }),
    mk(3, "Palletizer gripper pad wear check", ["mach-robot", "Palletizing robot"], L1, "open", "normal", null, 3, 20),
    mk(4, "Case wrapper film splice sensor misreads", ["mach-wrap", "Case wrapper"], L2, "waiting_parts", "normal", sam, -1, 140),
    mk(5, "Air compressor oil carry-over inspection", ["mach-air", "Main air compressor"], L4, "open", "low", null, null, 12),
    mk(6, "Cap press guard interlock re-test", ["mach-press", "Cap press"], L1, "done", "normal", maria, -5, 200),
    mk(7, "Case wrapper jam clearing on infeed", ["mach-wrap", "Case wrapper"], L2, "assigned", "high", dev, 0, 6),
    mk(8, "Check filler line HMI touch calibration", ["mach-filler", "Filler PLC cell"], L1, "open", "low", null, -3, 70),
  ];
}

const noopSubscribe = () => () => {};
/** Today's plant day (YYYY-MM-DD). Empty during the server render so a page never freezes a date at build time. */
export function useToday(): string {
  return useSyncExternalStore(noopSubscribe, () => dayOf(new Date()), () => "");
}
