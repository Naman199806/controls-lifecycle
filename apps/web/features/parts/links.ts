/**
 * Deep links that prefill the next screen (brief 90). Every cross-feature link in the app is built here so
 * the parameters stay the same everywhere; docs/integration-map.md lists them. Pure: unit-tested.
 */
import type { PartContext } from "./types";

const enc = encodeURIComponent;

function qs(params: Record<string, string | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** Select a part, prefilled: `?plant=&catalog=&from=troubleshoot|retrofit|proposal|...`. */
export function selectHref(o: { plant?: string | null; catalog?: string | null; from?: PartContext | null }): string {
  return `/select${qs({ plant: o.plant, catalog: o.catalog, from: o.from })}`;
}

/** Spares page filtered to one catalog number: `?plant=&catalog=`. */
export function sparesHref(o: { plant?: string | null; catalog?: string | null }): string {
  return `/spares${qs({ plant: o.plant, catalog: o.catalog })}`;
}

/** Troubleshoot a machine with the fault code filled in: `?code=`. */
export function troubleshootHref(machineId: string, code?: string | null): string {
  return `/machines/${enc(machineId)}/troubleshoot${qs({ code })}`;
}

/** Improvement proposals for a line, opened on one loss: `?loss=` (reason code). */
export function proposalsHref(lineId: string, loss?: string | null): string {
  return `/lines/${enc(lineId)}/proposals${qs({ loss })}`;
}

/** CAD parts for a machine: `/cad?machine=`. */
export function cadHref(machineId?: string | null): string {
  return `/cad${qs({ machine: machineId })}`;
}

/** The device page's Replacement tab: the existing rule verdict for a candidate part. */
export function replacementHref(deviceId: string): string {
  return `/devices/${enc(deviceId)}?tab=replacement`;
}

export function machineHref(machineId: string, tab?: string | null): string {
  return `/machines/${enc(machineId)}${tab ? `/${tab}` : ""}`;
}

export function lineHref(lineId: string, tab?: string | null): string {
  return `/lines/${enc(lineId)}${tab ? `/${tab}` : ""}`;
}

/** Reads the prefill parameters a screen accepts. Unknown `from` values are dropped. */
const FROM: PartContext[] = ["selection", "troubleshoot", "retrofit", "cad", "proposal", "manual", "device", "spares"];
export function readPrefill(get: (k: string) => string | null): { plant: string | null; catalog: string | null; from: PartContext | null } {
  const clean = (v: string | null) => (v && v.trim() ? v.trim().slice(0, 100) : null);
  const from = get("from");
  return { plant: clean(get("plant")), catalog: clean(get("catalog")), from: FROM.includes(from as PartContext) ? (from as PartContext) : null };
}
