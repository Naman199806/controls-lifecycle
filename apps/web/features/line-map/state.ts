/** Pure: the state each machine is drawn in, and which one holds the line back. Read-only, no I/O. */
import type { LiveMachine } from "../live/types";

export type MapState = "running" | "stopped" | "faulted" | "starved" | "blocked" | "idle" | "nodata";

/** Word, glyph and colours per state. The word and the glyph are always drawn: colour is never the only signal. */
export const MAP_STATES: Record<MapState, { label: string; glyph: string; box: string; pill: string }> = {
  running: { label: "Running", glyph: "▶", box: "border-success bg-success-soft", pill: "text-success" },
  stopped: { label: "Stopped", glyph: "■", box: "border-status-eol bg-status-eol-soft", pill: "text-status-eol" },
  faulted: { label: "Faulted", glyph: "✕", box: "border-danger bg-danger-soft", pill: "text-danger" },
  starved: { label: "Starved", glyph: "◁", box: "border-info bg-info-soft", pill: "text-info" },
  blocked: { label: "Blocked", glyph: "▷", box: "border-info bg-info-soft", pill: "text-info" },
  idle: { label: "Idle", glyph: "‖", box: "border-info bg-info-soft", pill: "text-info" },
  nodata: { label: "No data", glyph: "?", box: "border-dashed border-line-strong bg-status-unknown-soft", pill: "text-status-unknown" },
};

export interface MachineStatus {
  state: MapState;
  /** The current stop reason, only while stopped or faulted. */
  reason: string | null;
  since: string | null;
}

/** The live endpoint reports starved and blocked machines as "idle"; their reason says which. Old data is no data. */
export function statusOf(m: LiveMachine | undefined): MachineStatus {
  if (!m || m.state === "unknown" || m.stale) return { state: "nodata", reason: null, since: null };
  if (m.state === "idle") {
    const why = `${m.reason_code ?? ""} ${m.reason_text ?? ""}`.toLowerCase();
    const starved = why.includes("starv"), blocked = why.includes("block");
    return { state: starved && !blocked ? "starved" : blocked && !starved ? "blocked" : "idle", reason: null, since: m.since };
  }
  const down = m.state === "stopped" || m.state === "faulted";
  return { state: m.state, reason: down ? m.reason_text ?? m.reason_code ?? "No reason given" : null, since: m.since };
}

export const CONSTRAINT_RULE =
  "Holding the line back: the machine that has gone longest working or down without waiting for product (idle, starved or blocked).";
export const CONSTRAINT_SOURCE = "Active-period method, Roser, Nakano and Tanaka, 2001";

/** Active = working or down for its own reasons; waiting for a neighbour (or no data) ends the period. */
const ACTIVE: ReadonlySet<MapState> = new Set(["running", "stopped", "faulted"]);

/**
 * When each active machine's unbroken active period began. A machine that was active at the last poll keeps its start
 * through changes such as running to faulted; one first seen now starts when its current state did.
 */
export function trackActive(previous: ReadonlyMap<string, number>, machines: ReadonlyArray<LiveMachine>): Map<string, number> {
  const next = new Map<string, number>();
  for (const m of machines) {
    const s = statusOf(m);
    if (!ACTIVE.has(s.state) || !s.since) continue;
    next.set(m.id, Math.min(previous.get(m.id) ?? Infinity, Date.parse(s.since)));
  }
  return next;
}

/** The one machine with the longest active period. None with fewer than two machines reporting, or on a tie. */
export function constraintOf(active: ReadonlyMap<string, number>, machines: ReadonlyArray<LiveMachine>): string | null {
  if (machines.filter((m) => statusOf(m).state !== "nodata").length < 2) return null;
  let best: string | null = null, at = Infinity, tie = false;
  for (const [id, since] of active) {
    if (since < at) { best = id; at = since; tie = false; }
    else if (since === at) tie = true;
  }
  return tie ? null : best;
}
