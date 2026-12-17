/**
 * Machine › History (brief 143, from the brief 104 addendum): one dated timeline of everything that happened to a
 * machine: stops, work orders, fixes, PLC program changes, part swaps, lockouts and PMs done. Read from the existing
 * lists; this only merges, orders and filters them. Pure: unit-tested.
 */
import { minutesText } from "../metric-source/format";

export type HistoryKind = "incident" | "fix" | "work_order" | "part_swap" | "plc_change" | "loto" | "pm_done";

export interface HistoryEvent { at: string; kind: HistoryKind; title: string; detail: string | null; href: string | null }

export const KIND_LABEL: Record<HistoryKind, string> = {
  incident: "Stop", fix: "Fix", work_order: "Work order", part_swap: "Part swap", plc_change: "PLC change", loto: "Lockout", pm_done: "PM done",
};

/** Filter chips, in this order. */
export const HISTORY_KINDS: HistoryKind[] = ["incident", "work_order", "fix", "plc_change", "part_swap", "loto", "pm_done"];

const enc = encodeURIComponent;

export interface HistorySources {
  machineId: string;
  lineId?: string | null;
  incidents?: { id: string; title: string; status: string; started_at: string; fault_code: string | null; resolved_at?: string | null; fix_text?: string | null }[];
  workOrders?: { id: string; external_id: string; opened_at: string; description: string | null; downtime_minutes: number | null; is_failure: boolean; part_ref?: string | null; closed_at?: string | null }[];
  plcVersions?: { id: string; imported_at: string; filename: string | null; note: string | null }[];
  loto?: { id: string; locked_at: string; reason: string; status: string }[];
  pms?: { id: string; title: string; last_done_at: string | null }[];
}

/** Newest first; ties keep a stable order by kind then title. Bad dates are dropped, never shown as "Invalid Date". */
export function buildHistory(src: HistorySources, limit = 300): HistoryEvent[] {
  const m = `/machines/${enc(src.machineId)}`;
  const wo = (w: NonNullable<HistorySources["workOrders"]>[number]) =>
    [w.is_failure ? "failure" : null, w.downtime_minutes ? `${minutesText(w.downtime_minutes)} down` : null].filter(Boolean).join(" · ") || null;
  const out: HistoryEvent[] = [
    ...(src.incidents ?? []).map((i) => ({ at: i.started_at, kind: "incident" as const, title: i.title,
      detail: [i.fault_code, i.status].filter(Boolean).join(" · ") || null, href: `/incidents/${enc(i.id)}` })),
    // The fix of a resolved stop is its own event, at the time it was resolved.
    ...(src.incidents ?? []).filter((i) => i.resolved_at && i.fix_text).map((i) => ({ at: i.resolved_at!, kind: "fix" as const,
      title: i.fix_text!, detail: `Fixed: ${i.title}`, href: `/incidents/${enc(i.id)}` })),
    // A work order that names a replaced part is a part swap.
    ...(src.workOrders ?? []).map((w) => (w.part_ref
      ? { at: w.opened_at, kind: "part_swap" as const, title: w.description ?? `Part ${w.part_ref}`,
        detail: [`Part ${w.part_ref}`, `WO ${w.external_id}`, wo(w)].filter(Boolean).join(" · "), href: `${m}/work-orders` }
      : { at: w.opened_at, kind: "work_order" as const, title: w.description ?? `Work order ${w.external_id}`, detail: wo(w), href: `${m}/work-orders` })),
    ...(src.plcVersions ?? []).map((v) => ({ at: v.imported_at, kind: "plc_change" as const, title: v.note ?? `New program version${v.filename ? `: ${v.filename}` : ""}`,
      detail: v.filename, href: `${m}/changes` })),
    ...(src.loto ?? []).map((r) => ({ at: r.locked_at, kind: "loto" as const, title: r.reason, detail: r.status,
      href: src.lineId ? `/lines/${enc(src.lineId)}/loto/${enc(r.id)}` : `${m}/loto` })),
    ...(src.pms ?? []).filter((p) => p.last_done_at).map((p) => ({ at: p.last_done_at!, kind: "pm_done" as const, title: p.title, detail: null, href: `${m}/pm?view=tasks` })),
  ];
  return out.filter((e) => !Number.isNaN(Date.parse(e.at)))
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at) || a.kind.localeCompare(b.kind) || a.title.localeCompare(b.title))
    .slice(0, limit);
}

/** Only the chosen kinds; an empty choice means every kind. */
export function filterHistory(events: HistoryEvent[], kinds: ReadonlySet<HistoryKind>): HistoryEvent[] {
  return kinds.size ? events.filter((e) => kinds.has(e.kind)) : events;
}

/** How many events of each kind, for the chip counts. */
export function countByKind(events: HistoryEvent[]): Record<HistoryKind, number> {
  const c = Object.fromEntries(HISTORY_KINDS.map((k) => [k, 0])) as Record<HistoryKind, number>;
  for (const e of events) c[e.kind] += 1;
  return c;
}
