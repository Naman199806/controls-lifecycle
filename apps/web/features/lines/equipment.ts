/** Line › Equipment (brief 143): the order of the machine tree. Pure: unit-tested. */
export type TreeState = "running" | "stopped" | "idle" | "unknown";
export interface TreeMachine { id: string; name: string; state: TreeState; stateLabel: string; openStops: number; criticality: number | null }

const ORDER: Record<TreeState, number> = { stopped: 0, idle: 1, unknown: 2, running: 3 };

/** Stopped first, then idle, unknown and running; more open stops and higher criticality first; then by name. */
export function orderTree(rows: TreeMachine[]): TreeMachine[] {
  return [...rows].sort((a, b) => ORDER[a.state] - ORDER[b.state] || b.openStops - a.openStops || (b.criticality ?? 0) - (a.criticality ?? 0) || a.name.localeCompare(b.name));
}
