/**
 * Sourcing view logic. Pure: unit-tested. The comparison (cheapest acceptable, fastest, risk flags, whether a
 * quote may be chosen) comes from rules.sourcing on the API; nothing here re-decides it, it only orders and words it.
 */
import type {
  Comparison, Condition, Flag, OnOrderItem, Quote, QuoteFields, QuoteResult, Recipient, Rfq, RfqCreate, RfqLineIn,
  RfqSource, RfqStatus, Severity, SupplierKind,
} from "./types";

export const CONDITIONS: Condition[] = ["new", "surplus", "refurbished", "used"];
export const CONDITION_LABEL: Record<Condition, string> = { new: "New", surplus: "Surplus (new, unused)", refurbished: "Refurbished", used: "Used" };
export const KIND_LABEL: Record<SupplierKind, string> = {
  authorized: "Authorized distributor", refurbisher: "Refurbisher", surplus: "Surplus dealer", other: "Other",
};
export const STATUS_STYLE: Record<RfqStatus, { label: string; tone: "neutral" | "accent" | "success" | "danger" | "info" }> = {
  draft: { label: "Draft", tone: "neutral" },
  sent: { label: "Sent", tone: "info" },
  quoting: { label: "Quotes in", tone: "accent" },
  decided: { label: "Decided", tone: "success" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};
export const SEVERITY_TONE: Record<Severity, "danger" | "accent" | "neutral"> = { block: "danger", warn: "accent", info: "neutral" };
export const NO_ORDERS = "Quotes and decisions only. Racklore sends no e-mail, places no orders and takes no payments.";
export const AI_LABEL = "AI extraction · needs review";
export const RULE_LABEL = "Rule verdict";
const SOURCES: RfqSource[] = ["spares", "lifecycle", "device", "selection", "troubleshoot", "retrofit", "cad", "proposal", "manual", "work_order", "other"];

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** "Get quotes" from anywhere a part shows (brief 90 component action): opens a new RFQ prefilled. */
export function getQuotesHref(o: { catalog: string; line?: string | null; machine?: string | null; device?: string | null;
  qty?: number | null; manufacturer?: string | null; from?: RfqSource | null; safety?: boolean }): string {
  return `/sourcing/new${qs({ line: o.line, machine: o.machine, device: o.device, catalog: o.catalog, qty: o.qty,
    manufacturer: o.manufacturer, from: o.from, safety: o.safety ? 1 : null })}`;
}

export function sourcingHref(lineId?: string | null): string {
  return `/sourcing${qs({ line: lineId })}`;
}

export function rfqHref(id: string): string {
  return `/sourcing/${encodeURIComponent(id)}`;
}

export interface RfqPrefill {
  line: string | null; machine: string | null; device: string | null; catalog: string | null; qty: number;
  from: RfqSource | null; manufacturer: string | null; safety: boolean;
}

export function readRfqPrefill(get: (k: string) => string | null): RfqPrefill {
  const clean = (v: string | null, n = 100) => (v && v.trim() ? v.trim().slice(0, n) : null);
  const q = Number.parseInt(get("qty") ?? "", 10);
  const from = get("from");
  return {
    line: clean(get("line")), machine: clean(get("machine")), device: clean(get("device")), catalog: clean(get("catalog")),
    qty: Number.isFinite(q) && q >= 1 && q <= 100000 ? q : 1,
    from: SOURCES.includes(from as RfqSource) ? (from as RfqSource) : null,
    manufacturer: clean(get("manufacturer"), 200), safety: get("safety") === "1",
  };
}

function addDays(isoDay: string, n: number): string {
  const d = new Date(`${isoDay}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** One RFQ line from the prefill. A safety part starts as "new only"; the buyer may widen it. */
export function rfqLineFromPrefill(p: Pick<RfqPrefill, "catalog" | "qty" | "manufacturer" | "safety" | "device">, today: string): RfqLineIn {
  return {
    catalog_number: p.catalog ?? "", quantity: p.qty, need_by: addDays(today, 14),
    conditions_allowed: p.safety ? ["new"] : ["new", "refurbished", "surplus"], safety_part: p.safety,
    manufacturer: p.manufacturer, description: null, device_id: p.device,
  };
}

export function emptyLine(today: string): RfqLineIn {
  return rfqLineFromPrefill({ catalog: null, qty: 1, manufacturer: null, safety: false, device: null }, today);
}

/** "1756-L61/B x2" / "1769-L33ER, 3" / "440R-S12R2": one part per line, quantity optional. */
export function splitLines(text: string): Array<{ catalog: string; qty: number }> {
  const out: Array<{ catalog: string; qty: number }> = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = line.match(/^(.+?)(?:\s*[x×,;\t]\s*|\s+)(\d{1,6})$/i);
    out.push(m ? { catalog: m[1].trim(), qty: Number(m[2]) } : { catalog: line, qty: 1 });
  }
  return out.slice(0, 50);
}

export function validateRfq(b: RfqCreate): string[] {
  const out: string[] = [];
  if (!b.line_id) out.push("Pick a line.");
  if (b.supplier_ids.length === 0) out.push("Pick at least one supplier.");
  if (b.lines.length === 0) out.push("Add a part.");
  b.lines.forEach((l, i) => {
    if (!l.catalog_number.trim()) out.push(`Part ${i + 1}: enter a catalog number.`);
    if (!(l.quantity >= 1)) out.push(`Part ${i + 1}: quantity must be 1 or more.`);
    if (l.conditions_allowed.length === 0) out.push(`Part ${i + 1}: allow at least one condition.`);
  });
  return out;
}

export function formatMoney(v: string | null | undefined, currency: string | null | undefined): string {
  if (v == null || v === "") return "No price";
  const n = Number(v);
  if (!Number.isFinite(n)) return `${v} ${currency ?? ""}`.trim();
  return `${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency ?? ""}`.trim();
}

export function onOrderText(items: Pick<OnOrderItem, "quantity" | "supplier_name" | "expected_on">[]): string | null {
  if (items.length === 0) return null;
  const qty = items.reduce((a, i) => a + i.quantity, 0);
  if (items.length === 1) {
    const i = items[0];
    return `${qty} on order · ${i.supplier_name}${i.expected_on ? ` · expected ${i.expected_on}` : ""}`;
  }
  return `${qty} on order from ${new Set(items.map((i) => i.supplier_name)).size} suppliers`;
}

export function picksFor(c: Comparison, quoteId: string): string[] {
  const out: string[] = [];
  if (c.cheapest_acceptable === quoteId) out.push("Cheapest acceptable");
  if (c.fastest_acceptable === quoteId) out.push("Fastest acceptable");
  return out;
}

export type RowState = "needs_confirm" | "blocked" | "choosable" | "chosen" | "other_chosen" | "withdrawn";

export function quoteRowState(r: QuoteResult | undefined, status: Quote["status"], chosenQuoteId: string | null): RowState {
  if (status === "withdrawn") return "withdrawn";
  if (chosenQuoteId) return r && chosenQuoteId === r.quote_id ? "chosen" : "other_chosen";
  if (status === "extracted") return "needs_confirm";
  if (!r || !r.acceptable) return "blocked";
  return "choosable";
}

const SEV_ORDER: Record<Severity, number> = { block: 0, warn: 1, info: 2 };
export function flagSummary(r: QuoteResult): Flag[] {
  return [...r.flags].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
}

/** Picks first (cheapest, then fastest), then acceptable by total price, then the rest. */
export function sortQuotes(c: Comparison): QuoteResult[] {
  const rank = (r: QuoteResult) => (r.quote_id === c.cheapest_acceptable ? 0 : r.quote_id === c.fastest_acceptable ? 1 : r.acceptable ? 2 : 3);
  const price = (r: QuoteResult) => (r.total_price == null ? Number.POSITIVE_INFINITY : Number(r.total_price));
  return [...c.quotes].sort((a, b) => rank(a) - rank(b) || price(a) - price(b) || a.supplier_name.localeCompare(b.supplier_name));
}

/** The confirm request: the person's values, empty strings as null, currency upper case. */
export function confirmBody(q: QuoteFields): QuoteFields {
  const s = (v: string | null | undefined) => (v == null || String(v).trim() === "" ? null : String(v).trim());
  const n = (v: number | string | null | undefined) => (v == null || v === "" ? null : Number(v));
  return {
    catalog_number: s(q.catalog_number), condition: q.condition || null, unit_price: s(q.unit_price),
    currency: s(q.currency)?.toUpperCase() ?? null, quantity_available: n(q.quantity_available),
    lead_time_days: n(q.lead_time_days), warranty_months: n(q.warranty_months), traceable: q.traceable ?? null,
    valid_until: s(q.valid_until),
  };
}

export function sentLabel(r: Pick<Recipient, "sent_at" | "channel">): string {
  if (!r.sent_at) return "Not sent yet";
  const how = r.channel === "copy" ? "copied text" : r.channel ?? "email";
  return `Sent ${r.sent_at.slice(0, 10)} by ${how}`;
}

/** The one next step for the buyer, from the RFQ's state. */
export function nextSteps(r: Rfq): string | null {
  if (r.status === "cancelled") return null;
  if (r.status === "decided") return "Buy through your own purchasing system, then mark each part received when it arrives.";
  const unsent = r.recipients.filter((x) => !x.sent_at).length;
  const extracted = r.lines.reduce((a, l) => a + l.quotes.filter((q) => q.status === "extracted").length, 0);
  if (extracted > 0) return `Confirm ${extracted} extracted quote${extracted > 1 ? "s" : ""} against the supplier's words.`;
  if (r.status === "draft" || unsent === r.recipients.length) return "Send the RFQ to your suppliers from your own mail, then mark each one sent.";
  const open = r.lines.filter((l) => !l.decision).length;
  const quoted = r.lines.some((l) => l.quotes.some((q) => q.status === "confirmed"));
  if (!quoted) return "Paste each supplier's reply when it comes in.";
  return `Choose a quote for ${open} part${open === 1 ? "" : "s"}, and say why.`;
}

export const FIELD_LABEL: Record<keyof QuoteFields, string> = {
  catalog_number: "Catalog number", condition: "Condition", unit_price: "Unit price", currency: "Currency",
  quantity_available: "Quantity available", lead_time_days: "Lead time (days)", warranty_months: "Warranty (months)",
  traceable: "Traceable to the manufacturer", valid_until: "Quote valid until",
};
export const FIELD_KEYS = Object.keys(FIELD_LABEL) as Array<keyof QuoteFields>;
