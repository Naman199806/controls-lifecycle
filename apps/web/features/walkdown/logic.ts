/**
 * Pure walkdown logic: cabinets, per-device state, progress, and "seen vs PLC file" differences.
 * Display only: nothing here says a part is compatible or safe to install.
 */
import type { Device, StoredDevice } from "../../lib/types";
import type { ObservationIn, ObservationKind } from "./types";

export const UNASSIGNED = "Unassigned";
const CHECK_KINDS: ObservationKind[] = ["confirm", "wrong_part", "missing"];

export function uuid(): string {
  const c = globalThis.crypto;
  if (c?.randomUUID) return c.randomUUID();
  const b = new Uint8Array(16);
  if (c?.getRandomValues) c.getRandomValues(b);
  else for (let i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function makeObservation(kind: ObservationKind, fields: Omit<Partial<ObservationIn>, "id" | "kind"> = {}): ObservationIn {
  return { id: uuid(), kind, observed_at: new Date().toISOString(), origin: "person", ...fields };
}

export interface Cabinet {
  name: string;
  devices: StoredDevice[];
  added: ObservationIn[];
}

/** Cabinets/racks from each device's parent (chassis). Devices with no parent go to "Unassigned", listed last. */
export function groupByCabinet(devices: StoredDevice[], observations: ObservationIn[] = []): Cabinet[] {
  const map = new Map<string, Cabinet>();
  const get = (name: string) => {
    let c = map.get(name);
    if (!c) map.set(name, (c = { name, devices: [], added: [] }));
    return c;
  };
  for (const d of devices) get(d.device.parent?.trim() || UNASSIGNED).devices.push(d);
  for (const o of observations) if (o.kind === "add_device") get(o.cabinet?.trim() || UNASSIGNED).added.push(o);
  for (const c of map.values()) {
    c.devices.sort((a, b) => (a.device.slot ?? 999) - (b.device.slot ?? 999) || a.device.name.localeCompare(b.device.name));
  }
  return [...map.values()].sort((a, b) =>
    a.name === UNASSIGNED ? 1 : b.name === UNASSIGNED ? -1 : a.name.localeCompare(b.name));
}

export interface DeviceLatest {
  check?: ObservationIn;
  spares?: number;
  notes: string[];
  nameplate?: ObservationIn;
}

const time = (o: { observed_at: string }) => Date.parse(o.observed_at) || 0;

/** The newest check (confirm / wrong part / missing), spares count and nameplate read per device. */
export function latestByDevice(observations: ObservationIn[]): Map<string, DeviceLatest> {
  const out = new Map<string, DeviceLatest>();
  const sorted = [...observations].sort((a, b) => time(a) - time(b));
  for (const o of sorted) {
    if (!o.device_id) continue;
    const cur = out.get(o.device_id) ?? { notes: [] };
    if (CHECK_KINDS.includes(o.kind)) cur.check = o;
    if (o.kind === "spares" && o.spares_on_shelf != null) cur.spares = o.spares_on_shelf;
    if (o.kind === "nameplate") cur.nameplate = o;
    if (o.note) cur.notes.push(o.note);
    out.set(o.device_id, cur);
  }
  return out;
}

export type DeviceState = "unchecked" | "confirmed" | "wrong_part" | "missing";

export function deviceState(latest: DeviceLatest | undefined): DeviceState {
  const k = latest?.check?.kind;
  return k === "confirm" ? "confirmed" : k === "wrong_part" ? "wrong_part" : k === "missing" ? "missing" : "unchecked";
}

export const STATE_LABEL: Record<DeviceState, string> = {
  unchecked: "Not checked", confirmed: "Confirmed", wrong_part: "Wrong part", missing: "Missing",
};

export interface Progress { checked: number; total: number; pct: number; wrong: number; missing: number }

export function progress(devices: StoredDevice[], observations: ObservationIn[]): Progress {
  const latest = latestByDevice(observations);
  let checked = 0, wrong = 0, missing = 0;
  for (const d of devices) {
    const s = deviceState(latest.get(d.id));
    if (s !== "unchecked") checked += 1;
    if (s === "wrong_part") wrong += 1;
    if (s === "missing") missing += 1;
  }
  const total = devices.length;
  return { checked, total, pct: total ? Math.round((checked / total) * 100) : 0, wrong, missing };
}

/** Index of the next unchecked device after `from` (wrapping), or -1 when all are checked. */
export function nextUnchecked(devices: StoredDevice[], latest: Map<string, DeviceLatest>, from: number): number {
  for (let i = 1; i <= devices.length; i++) {
    const j = (from + i) % devices.length;
    if (deviceState(latest.get(devices[j].id)) === "unchecked") return j;
  }
  return -1;
}

export function splitCatalog(raw: string): { base: string; series: string | null } {
  const [base, series] = raw.replace(/\s+/g, "").toUpperCase().split("/", 2);
  return { base, series: series || null };
}

/** True when two catalog numbers name different parts (series compared only when both have one). */
export function catalogDiffers(a: string, b: string): boolean {
  const x = splitCatalog(a), y = splitCatalog(b);
  if (x.base !== y.base) return true;
  return !!(x.series && y.series && x.series !== y.series);
}

export interface SeenDifference {
  kind: "wrong_part" | "missing" | "nameplate";
  seen: string | null;
  ai: boolean;
  confidence: number | null;
  observed_at: string;
  observed_by?: string | null;
}

type SeenObs = Pick<ObservationIn, "kind" | "observed_at"> & Partial<ObservationIn> & { observed_by?: string | null };

/** What a walkdown saw that differs from the PLC file, from the newest relevant observation. */
export function seenDifference(plc: Pick<Device, "raw_catalog_number">, observations: SeenObs[]): SeenDifference | null {
  const relevant = observations
    .filter((o) => CHECK_KINDS.includes(o.kind) || (o.kind === "nameplate" && o.seen_catalog_number))
    .sort((a, b) => time(b) - time(a));
  const o = relevant[0];
  if (!o || o.kind === "confirm") return null;
  if (o.kind === "missing") {
    return { kind: "missing", seen: null, ai: false, confidence: null, observed_at: o.observed_at, observed_by: o.observed_by };
  }
  const seen = o.seen_catalog_number ?? "";
  if (!seen || !catalogDiffers(plc.raw_catalog_number, seen)) return null;
  return {
    kind: o.kind === "nameplate" ? "nameplate" : "wrong_part", seen,
    ai: o.origin === "nameplate_ai", confidence: o.confidence ?? null, observed_at: o.observed_at, observed_by: o.observed_by,
  };
}
