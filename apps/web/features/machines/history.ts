/**
 * Machine › Maintenance & history › History (brief 104 addendum): one dated timeline of everything that happened to
 * a machine: incidents, work orders, PLC program changes, lockouts and PMs done. Read from the existing lists; this
 * only merges and orders them. Pure: unit-tested.
 */
export type HistoryKind = "incident" | "work_order" | "plc_change" | "loto" | "pm_done";

export interface HistoryEvent { at: string; kind: HistoryKind; title: string; detail: string | null; href: string | null }

export const KIND_LABEL: Record<HistoryKind, string> = {
  incident: "Incident", work_order: "Work order", plc_change: "PLC change", loto: "Lockout", pm_done: "PM done",
};

const enc = encodeURIComponent;

export interface HistorySources {
  machineId: string;
  lineId?: string | null;
  incidents?: { id: string; title: string; status: string; started_at: string; fault_code: string | null }[];
  workOrders?: { id: string; external_id: string; opened_at: string; description: string | null; downtime_minutes: number | null; is_failure: boolean }[];
  plcVersions?: { id: string; imported_at: string; filename: string | null; note: string | null }[];
  loto?: { id: string; locked_at: string; reason: string; status: string }[];
  pms?: { id: string; title: string; last_done_at: string | null }[];
}

/** Newest first; ties keep a stable order by kind then title. Bad dates are dropped, never shown as "Invalid Date". */
export function buildHistory(src: HistorySources, limit = 300): HistoryEvent[] {
  const m = `/machines/${enc(src.machineId)}`;
  const out: HistoryEvent[] = [
    ...(src.incidents ?? []).map((i) => ({ at: i.started_at, kind: "incident" as const, title: i.title,
      detail: [i.fault_code, i.status].filter(Boolean).join(" · ") || null, href: `/incidents/${enc(i.id)}` })),
    ...(src.workOrders ?? []).map((w) => ({ at: w.opened_at, kind: "work_order" as const, title: w.description ?? `Work order ${w.external_id}`,
      detail: [w.is_failure ? "failure" : null, w.downtime_minutes ? `${Math.round(w.downtime_minutes)} min down` : null].filter(Boolean).join(" · ") || null,
      href: `${m}/work-orders` })),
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
