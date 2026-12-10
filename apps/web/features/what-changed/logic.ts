/** Pure helpers for the "what changed this week" card (brief 157). Nothing here decides: the server's fixed rule
 *  picks the changes and the drivers; these only label and link them. */
import type { WhatChanged, WhatChangedChange, WhatChangedDriver, WhatChangedDriverKind } from "./types";

export const DRIVER_LABEL: Record<WhatChangedDriverKind, string> = {
  fault_code: "Fault code",
  plc_change: "PLC change",
  part_swap: "Part swap",
  new_shift: "New shift",
  new_product: "New product",
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-03" -> "Dec 3" (dates are UTC days from the server; no time-zone shift). */
export function dayLabel(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}`;
}

export function weekLabel(w: WhatChanged): string {
  const r = w.result;
  return `${dayLabel(r.week.start)} to ${dayLabel(r.week.end)}, against the ${r.baseline.days} days before`;
}

/** Up is worse for every figure we track (more downtime, longer repairs, more stops). */
export function changeTone(c: WhatChangedChange): "danger" | "success" {
  return c.direction === "up" ? "danger" : "success";
}

export function changeBadge(c: WhatChangedChange): string {
  if (c.pct == null) return "New";
  const n = Math.round(Math.abs(c.pct));
  return `${c.direction === "up" ? "+" : "−"}${n}%`;
}

/** Where a driver's record lives in the app, when we have a page for it. */
export function driverHref(d: WhatChangedDriver, machineIds: Record<string, string>): string | null {
  const mid = d.machine ? machineIds[d.machine] : undefined;
  if (!mid) return null;
  const m = `/machines/${encodeURIComponent(mid)}`;
  if (d.kind === "plc_change") return `${m}/changes`;
  if (d.kind === "part_swap") return `${m}/work-orders`;
  if (d.kind === "fault_code") return `${m}/downtime`;
  return null;
}

/** The changes shown under the card: the headline first, then the rest, at most `max`. */
export function listedChanges(w: WhatChanged, max = 5): WhatChangedChange[] {
  const key = w.result.card.change_key;
  const head = w.result.changes.filter((c) => c.key === key);
  return [...head, ...w.result.changes.filter((c) => c.key !== key)].slice(0, max);
}

export function hasChange(w: WhatChanged): boolean {
  return w.result.card.change_key != null;
}
