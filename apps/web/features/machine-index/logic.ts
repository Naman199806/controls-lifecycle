/** Machines and HMI screens index (brief 167): search and line filter over the machines the caller can see. Pure. */
export interface IndexMachine { id: string; name: string; lineId: string; lineName: string; plantName: string; criticality?: number | null }

export type IndexKind = "machines" | "hmi";

/** Where a row opens: the machine page, or the machine's HMI setup (where the lineside view link is made). */
export function machineHref(kind: IndexKind, id: string): string {
  return kind === "hmi" ? `/hmi/setup/${encodeURIComponent(id)}` : `/machines/${encodeURIComponent(id)}`;
}

/** Case-insensitive match on machine, line and plant name; every word must match something. Then by plant, line, name. */
export function filterMachines(rows: IndexMachine[], query: string, lineId: string | null): IndexMachine[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return rows
    .filter((r) => (!lineId || r.lineId === lineId)
      && words.every((w) => `${r.name} ${r.lineName} ${r.plantName}`.toLowerCase().includes(w)))
    .sort((a, b) => a.plantName.localeCompare(b.plantName) || a.lineName.localeCompare(b.lineName) || a.name.localeCompare(b.name));
}

/** The lines present in the rows, for the line filter. */
export function lineChoices(rows: IndexMachine[]): { id: string; label: string }[] {
  const seen = new Map<string, string>();
  for (const r of rows) seen.set(r.lineId, `${r.plantName} · ${r.lineName}`);
  return [...seen].map(([id, label]) => ({ id, label })).sort((a, b) => a.label.localeCompare(b.label));
}

export const COPY: Record<IndexKind, { title: string; description: string; emptyTitle: string; emptyBody: string; open: string }> = {
  machines: {
    title: "Machines", description: "Every machine you can see, by line. Open one for its parts, history, work orders and manuals.",
    emptyTitle: "No machines yet",
    emptyBody: "Add a machine on a line's Equipment page, or upload a PLC project or a storeroom list in Add data and the machines appear here.",
    open: "Open",
  },
  hmi: {
    title: "HMI screens", description: "The lineside view for each machine: faults and answers on the operator's screen. View only; it cannot change anything on the machine.",
    emptyTitle: "No HMI screens yet",
    emptyBody: "An HMI screen belongs to a machine. Add a machine on a line's Equipment page, then open it here to set up its screen and link.",
    open: "Set up",
  },
};
