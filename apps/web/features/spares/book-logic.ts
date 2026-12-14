/** Pure rules for spares per line (brief 198). Mirrors services/api/src/api/spares_logic.py: plain arithmetic, no decisions about parts. */
import type { Coverage, Gap } from "./book-types";

export const LIFECYCLE_RANK: Record<string, number> = { active: 0, unknown: 1, active_mature: 2, end_of_life: 3, discontinued: 4 };
export const CRITICALITY_A = 4;

export function available(onHand: number, reserved: number): number {
  return Math.max(0, onHand - reserved);
}

/** Below minimum once reservations are taken out. A minimum of 0 means no minimum is set. */
export function isLow(onHand: number, reserved: number, min: number): boolean {
  return min > 0 && available(onHand, reserved) < min;
}

/** How many to buy to reach max (min when max is unset). 0 when the part is not low. */
export function reorderQty(onHand: number, reserved: number, min: number, max: number | null): number {
  if (!isLow(onHand, reserved, min)) return 0;
  const target = max !== null && max >= min ? max : min;
  return Math.max(0, target - available(onHand, reserved));
}

/** Null when the quantity can be reserved, otherwise the reason it cannot. */
export function reserveCheck(onHand: number, reserved: number, qty: number): string | null {
  if (!Number.isInteger(qty) || qty < 1) return "Quantity must be at least 1.";
  const avail = available(onHand, reserved);
  return qty > avail ? `Only ${avail} available (${onHand} on hand, ${reserved} reserved).` : null;
}

/** "1756 l61/b" -> ["1756L61", "B"]-style split used by the offline mock; the API does the real normalising. */
export function splitCatalog(raw: string): { base: string; series: string | null } {
  const t = raw.trim().toUpperCase().replace(/\s+/g, "");
  const m = /^(.+?)\/([A-Z0-9]{1,3})$/.exec(t);
  return m ? { base: m[1], series: m[2] } : { base: t, series: null };
}

export const partKey = (base: string, series: string | null) => `${base}|${series ?? ""}`;
export const display = (base: string, series: string | null) => (series ? `${base}/${series}` : base);

export interface LinePartIn {
  key: string; catalog_number: string; vendor: string; machine_name: string; qty_installed: number;
  criticality: number | null; lifecycle_status: string; lifecycle_source_url: string | null;
}
export interface StockLevelIn { on_hand: number; reserved: number; min_qty: number; lead_time_days: number | null }

/** Covered = at least max(1, min) available. Gaps are ranked by machine criticality, lifecycle, then lead time. */
export function lineCoverage(parts: LinePartIn[], stock: Map<string, StockLevelIn>): Pick<Coverage, "covered" | "total" | "gaps"> {
  const groups = new Map<string, LinePartIn[]>();
  for (const p of parts) groups.set(p.key, [...(groups.get(p.key) ?? []), p]);
  const gaps: Gap[] = [];
  for (const [key, g] of groups) {
    const lv = stock.get(key);
    const have = lv ? available(lv.on_hand, lv.reserved) : 0;
    const needed = Math.max(1, lv?.min_qty ?? 0);
    if (have >= needed) continue;
    const crits = g.map((x) => x.criticality).filter((c): c is number => c !== null);
    const top = crits.length ? Math.max(...crits) : null;
    const status = g.map((x) => x.lifecycle_status).reduce((a, b) => ((LIFECYCLE_RANK[b] ?? 1) > (LIFECYCLE_RANK[a] ?? 1) ? b : a));
    const src = g.find((x) => x.lifecycle_status === status && x.lifecycle_source_url)?.lifecycle_source_url ?? null;
    const lead = lv?.lead_time_days ?? null;
    const reasons = [lv ? `${have} available, ${needed} needed (source: storeroom stock)` : "not in the storeroom (source: storeroom stock)"];
    if (top !== null) reasons.push(`machine criticality ${top}/5${top >= CRITICALITY_A ? " (A machine)" : ""} (source: machine records)`);
    if (status === "end_of_life" || status === "discontinued") reasons.push(`lifecycle ${status.replace(/_/g, " ")} (source: ${src ?? "lifecycle record"})`);
    if (lead !== null) reasons.push(`lead time ${lead} days (source: storeroom stock)`);
    gaps.push({
      catalog_number: g[0].catalog_number, vendor: g[0].vendor, machines: [...new Set(g.map((x) => x.machine_name))].sort(),
      installed: g.reduce((n, x) => n + x.qty_installed, 0), available: have, needed, criticality: top,
      lifecycle_status: status, lead_time_days: lead, reasons,
    });
  }
  gaps.sort((a, b) => (b.criticality ?? 0) - (a.criticality ?? 0)
    || (LIFECYCLE_RANK[b.lifecycle_status] ?? 1) - (LIFECYCLE_RANK[a.lifecycle_status] ?? 1)
    || (b.lead_time_days ?? -1) - (a.lead_time_days ?? -1)
    || a.catalog_number.localeCompare(b.catalog_number));
  return { covered: groups.size - gaps.length, total: groups.size, gaps };
}

export function coverageHeadline(c: Pick<Coverage, "covered" | "total">): string {
  return c.total === 0 ? "No critical spares listed yet" : `Critical spares covered: ${c.covered} of ${c.total}`;
}

/** Splits "text (source: x)" so the citation shows apart from the reason. */
export function splitReason(reason: string): { text: string; source: string | null } {
  const m = /^(.*?)\s*\(source: (.*)\)\s*$/.exec(reason);
  return m ? { text: m[1], source: m[2] } : { text: reason, source: null };
}

// ---- CSV ----

export function csvCell(v: unknown): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cur = "", q = false;
  const src = text.replace(/^﻿/, "");
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (q) {
      if (ch === '"') { if (src[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { row.push(cur); cur = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i++;
      row.push(cur); cur = "";
      if (row.some((c) => c.trim() !== "")) rows.push(row);
      row = [];
    } else cur += ch;
  }
  row.push(cur);
  if (row.some((c) => c.trim() !== "")) rows.push(row);
  return rows;
}

const ALIASES: Record<string, string[]> = {
  catalog_number: ["catalog_number", "catalog", "part", "part_number", "partnumber", "part_no", "pn", "catalog_no"],
  vendor: ["vendor", "manufacturer", "make", "brand"],
  description: ["description", "desc", "name"],
  qty_installed: ["qty_installed", "qty", "quantity", "installed", "count"],
  critical: ["critical", "is_critical", "criticality"],
  on_hand: ["on_hand", "onhand", "qty_on_hand", "stock", "quantity_on_hand", "qty"],
  min_qty: ["min", "min_qty", "minimum", "reorder_point"],
  max_qty: ["max", "max_qty", "maximum"],
  bin: ["bin", "location", "bin_location", "storeroom_location"],
  unit_cost: ["unit_cost", "cost", "price", "unit_price"],
  lead_time_days: ["lead_time_days", "lead_time", "leadtime"],
};

/** Rows as {row, field: value} using the same header aliases as the API; throws a plain message when no catalog column exists. */
export function readTable(text: string, wanted: string[]): Record<string, string | number | null>[] {
  const [head, ...body] = parseCsv(text);
  if (!head) throw new Error("The file is empty.");
  const norm = head.map((h) => h.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, ""));
  const col: Record<string, number> = {};
  const used = new Set<number>();
  for (const f of wanted) {
    const i = ALIASES[f].map((a) => norm.indexOf(a)).find((n) => n >= 0 && !used.has(n));
    if (i !== undefined) { col[f] = i; used.add(i); }
  }
  if (col.catalog_number === undefined) throw new Error("No catalog number column found (use a header like catalog_number or part_number).");
  return body.map((r, n) => {
    const out: Record<string, string | number | null> = { row: n + 2 };
    for (const [f, i] of Object.entries(col)) { const v = (r[i] ?? "").trim(); out[f] = v === "" ? null : v; }
    return out;
  });
}

export const isYes = (v: unknown) => ["yes", "y", "true", "1", "critical", "x"].includes(String(v ?? "").trim().toLowerCase());

export function reorderCsv(rows: { catalog_number: string; vendor: string; description: string | null; bin: string | null; on_hand: number;
  reserved: number; min_qty: number; max_qty: number | null; reorder_qty: number; unit_cost: string | null; lead_time_days: number | null }[]): string {
  const head = "catalog_number,vendor,description,bin,on_hand,reserved,min,max,reorder_qty,unit_cost,lead_time_days";
  const lines = rows.map((r) => [r.catalog_number, r.vendor, r.description, r.bin, r.on_hand, r.reserved, r.min_qty, r.max_qty,
    r.reorder_qty, r.unit_cost, r.lead_time_days].map(csvCell).join(","));
  return [head, ...lines].join("\r\n") + "\r\n";
}
