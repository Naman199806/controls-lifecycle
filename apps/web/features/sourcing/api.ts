/**
 * Sourcing services. Every comparison and every "may this quote be chosen" comes from rules.sourcing on the API;
 * the web only shows it. Offline (no API configured) they serve the generated demo data (./demo-data), keep changes
 * in memory for the session and keep the last API-computed comparison (the rules cannot run in the browser).
 */
import { api, ApiError, API_CONFIGURED } from "@/lib/api";
import { loadSession, saveSession } from "@/lib/session-state";
import { DEMO_EXTRACT, DEMO_LINE, DEMO_MESSAGES, DEMO_PLANT, DEMO_POLICY, DEMO_REPLY, DEMO_RFQS, DEMO_SUPPLIERS } from "./demo-data";
import { confirmBody } from "./logic";
import type {
  Channel, DecisionIn, ExtractResult, LineSourcing, OnOrderPart, PlantSourcing, Policy, Quote, QuoteFields, Rfq, RfqCreate,
  RfqMessage, RfqSummary, Supplier, SupplierIn,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_RULES = "Sample data: the comparison runs on the API, so it shows the last result, not your changes.";
export const OFFLINE_AI = "Sample data: the AI reads replies on the API. Here it shows a reply it read earlier.";

interface Mock { suppliers: Supplier[]; rfqs: Record<string, Rfq>; n: number }
let mock: Mock | null = null;
const RFQ_KEY = "racklore.mock.sourcing.v1";
function db(): Mock {
  if (!mock) mock = loadSession<Mock>(RFQ_KEY) ?? { suppliers: structuredClone(DEMO_SUPPLIERS), rfqs: Object.fromEntries(structuredClone(DEMO_RFQS).map((r) => [r.id, r])), n: 0 };
  return mock;
}
function nf(what: string): never {
  throw new ApiError("STORE_NOT_FOUND", `${what} not found`, 404, null);
}
function bad(msg: string): never {
  throw new ApiError("STORE_INVALID_INPUT", msg, 422, null);
}
function rfq(id: string): Rfq {
  return db().rfqs[id] ?? nf("RFQ");
}
function nowIso(): string {
  return new Date().toISOString();
}
function summary(r: Rfq): RfqSummary {
  return { id: r.id, ref: r.ref, line_id: r.line_id, line_name: r.line_name, machine_id: r.machine_id, machine_name: r.machine_name,
    title: r.title, status: r.status, currency: r.currency, source: r.source, source_ref: r.source_ref, created_at: r.created_at,
    updated_at: r.updated_at };
}

export async function getPolicy(): Promise<Policy> {
  if (!API_CONFIGURED) return DEMO_POLICY;
  return api.get<Policy>("/sourcing/policy");
}

export async function listSuppliers(activeOnly = false): Promise<Supplier[]> {
  if (!API_CONFIGURED) { await pause(80); return db().suppliers.filter((s) => s.active || !activeOnly); }
  return (await api.get<{ items: Supplier[] }>("/sourcing/suppliers", { query: { active_only: activeOnly } })).items;
}

export async function saveSupplier(body: SupplierIn, id?: string): Promise<Supplier> {
  if (!API_CONFIGURED) {
    await pause(150);
    const d = db();
    if (d.suppliers.some((s) => s.name.toLowerCase() === body.name.trim().toLowerCase() && s.id !== id)) bad(`A supplier named ${body.name} already exists`);
    if (id) {
      const i = d.suppliers.findIndex((s) => s.id === id);
      if (i < 0) nf("Supplier");
      d.suppliers[i] = { ...d.suppliers[i], ...body, active: body.active ?? d.suppliers[i].active };
      return d.suppliers[i];
    }
    const s: Supplier = { ...body, id: `sup-${++d.n}`, active: true };
    d.suppliers.push(s);
    d.suppliers.sort((a, b) => a.name.localeCompare(b.name));
    return s;
  }
  return id ? api.put<Supplier>(`/sourcing/suppliers/${enc(id)}`, { body }) : api.post<Supplier>("/sourcing/suppliers", { body });
}

export async function getLineSourcing(lineId: string): Promise<LineSourcing> {
  if (!API_CONFIGURED) {
    await pause(120);
    const items = Object.values(db().rfqs).filter((r) => r.line_id === lineId).map(summary)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
    const counts = { draft: 0, sent: 0, quoting: 0, decided: 0, cancelled: 0 };
    items.forEach((r) => { counts[r.status] += 1; });
    return { ...DEMO_LINE, line_id: lineId, line_name: lineId === DEMO_LINE.line_id ? DEMO_LINE.line_name : "Line", items, counts,
      on_order: lineId === DEMO_LINE.line_id ? DEMO_LINE.on_order : [] };
  }
  return api.get<LineSourcing>(`/lines/${enc(lineId)}/sourcing`, { query: { limit: 200 } });
}

export async function getPlantSourcing(plantId: string): Promise<PlantSourcing> {
  if (!API_CONFIGURED) { await pause(120); return plantId === DEMO_PLANT.plant_id ? DEMO_PLANT : { plant_id: plantId, lines: [], totals: {} }; }
  return api.get<PlantSourcing>(`/plants/${enc(plantId)}/sourcing`);
}

export async function getRfq(id: string): Promise<Rfq> {
  if (!API_CONFIGURED) { await pause(100); return structuredClone(rfq(id)); }
  return api.get<Rfq>(`/sourcing/rfqs/${enc(id)}`);
}

export async function createRfq(body: RfqCreate): Promise<Rfq> {
  if (!API_CONFIGURED) {
    await pause(300);
    const d = db();
    const id = `rfq-demo-${++d.n}`;
    const sups = body.supplier_ids.map((sid) => d.suppliers.find((s) => s.id === sid) ?? nf("Supplier"));
    const r: Rfq = {
      id, ref: `RFQ-DEMO${d.n}`, line_id: body.line_id, line_name: body.line_id === DEMO_LINE.line_id ? DEMO_LINE.line_name : null,
      machine_id: body.machine_id, machine_name: null, title: body.title || `Quotes for ${body.lines[0]?.catalog_number}`,
      status: "draft", currency: body.currency, source: body.source, source_ref: body.source_ref, created_at: nowIso(),
      updated_at: nowIso(), note: body.note, notice: DEMO_RFQS[0].notice,
      recipients: sups.map((s) => ({ supplier_id: s.id, supplier_name: s.name, supplier_email: s.email, sent_at: null, channel: null })),
      lines: body.lines.map((l, i) => ({
        ...l, id: `${id}-l${i}`, catalog_number: l.catalog_number.trim().toUpperCase(), quotes: [], decision: null,
        comparison: { requirement: { catalog_number: l.catalog_number, manufacturer: l.manufacturer, quantity: l.quantity,
          need_by: l.need_by, conditions_allowed: l.conditions_allowed, safety_part: l.safety_part, currency: body.currency },
          quotes: [], cheapest_acceptable: null, fastest_acceptable: null, notes: [], policy_version: DEMO_POLICY.version, notice: DEMO_POLICY.notice },
      })),
    };
    d.rfqs[id] = r;
    saveSession(RFQ_KEY, d);
    return structuredClone(r);
  }
  return api.post<Rfq>("/sourcing/rfqs", { body });
}

export async function getMessages(id: string): Promise<RfqMessage[]> {
  if (!API_CONFIGURED) {
    await pause(80);
    const r = rfq(id);
    const known = DEMO_MESSAGES[id];
    if (known) return known.items.map((m) => ({ ...m, sent_at: r.recipients.find((x) => x.supplier_id === m.supplier_id)?.sent_at ?? null }));
    return r.recipients.map((x) => {
      const subject = `Request for quote ${r.ref}: ${r.title}`;
      const body = `Hello ${x.supplier_name},\n\nPlease quote the following parts:\n\n${r.lines.map((l, i) => `${i + 1}. ${l.catalog_number}\n   Quantity: ${l.quantity}`).join("\n\n")}\n\nThis is a request for quote, not a purchase order.\n\nThank you,`;
      return { supplier_id: x.supplier_id, supplier_name: x.supplier_name, to: x.supplier_email, subject, body,
        mailto: x.supplier_email ? `mailto:${x.supplier_email}?subject=${enc(subject)}&body=${enc(body)}` : null, sent_at: x.sent_at };
    });
  }
  return (await api.get<{ items: RfqMessage[] }>(`/sourcing/rfqs/${enc(id)}/messages`)).items;
}

export async function markSent(id: string, supplierId: string, channel: Channel): Promise<Rfq> {
  if (!API_CONFIGURED) {
    await pause(120);
    const r = rfq(id);
    const x = r.recipients.find((y) => y.supplier_id === supplierId) ?? nf("Supplier on this RFQ");
    x.sent_at ??= nowIso();
    x.channel ??= channel;
    if (r.status === "draft") r.status = "sent";
    return structuredClone(r);
  }
  return api.post<Rfq>(`/sourcing/rfqs/${enc(id)}/sent`, { body: { supplier_id: supplierId, channel } });
}

export async function cancelRfq(id: string): Promise<Rfq> {
  if (!API_CONFIGURED) {
    const r = rfq(id);
    if (r.status === "decided" || r.status === "cancelled") throw new ApiError("STORE_INVALID_TRANSITION", "This RFQ cannot be cancelled", 409, null);
    r.status = "cancelled";
    return structuredClone(r);
  }
  return api.post<Rfq>(`/sourcing/rfqs/${enc(id)}/cancel`);
}

export async function extractQuotes(id: string, supplierId: string, text: string): Promise<ExtractResult> {
  if (!API_CONFIGURED) {
    await pause(600);
    const r = rfq(id);
    if (id !== DEMO_REPLY.rfq_id) {
      return { ai_status: "not_configured", message: OFFLINE_AI, model: null, label: DEMO_EXTRACT.label, truncated: false, quotes: [], unmatched: 0, dropped: [] };
    }
    const have = new Set(r.lines.flatMap((l) => l.quotes.map((q) => q.id)));
    const fresh = DEMO_EXTRACT.quotes.filter((q) => !have.has(q.id));
    for (const q of fresh) r.lines.find((l) => l.id === q.rfq_line_id)?.quotes.push({ ...q, source_text: text });
    return { ...DEMO_EXTRACT, message: OFFLINE_AI, quotes: DEMO_EXTRACT.quotes };
  }
  return api.post<ExtractResult>(`/sourcing/rfqs/${enc(id)}/quotes/extract`, { body: { supplier_id: supplierId, text } });
}

export async function addQuote(id: string, body: QuoteFields & { rfq_line_id: string; supplier_id: string }): Promise<Quote> {
  if (!API_CONFIGURED) {
    await pause(150);
    const r = rfq(id);
    const l = r.lines.find((x) => x.id === body.rfq_line_id) ?? nf("RFQ line");
    const sup = db().suppliers.find((s) => s.id === body.supplier_id) ?? nf("Supplier");
    const q: Quote = { ...confirmBody(body), id: `q-demo-${++db().n}`, rfq_line_id: l.id, supplier_id: sup.id, supplier_name: sup.name,
      status: "confirmed", cited: {}, ai_label: null, source_text: null, confirmed_at: nowIso() };
    l.quotes.push(q);
    if (r.status === "draft" || r.status === "sent") r.status = "quoting";
    return q;
  }
  return api.post<Quote>(`/sourcing/rfqs/${enc(id)}/quotes`, { body: { ...confirmBody(body), rfq_line_id: body.rfq_line_id, supplier_id: body.supplier_id } });
}

function findQuote(quoteId: string): { r: Rfq; q: Quote } {
  for (const r of Object.values(db().rfqs)) for (const l of r.lines) for (const q of l.quotes) if (q.id === quoteId) return { r, q };
  return nf("Quote");
}

export async function confirmQuote(quoteId: string, fields: QuoteFields): Promise<Quote> {
  if (!API_CONFIGURED) {
    await pause(150);
    const { q } = findQuote(quoteId);
    Object.assign(q, confirmBody(fields), { status: "confirmed", confirmed_at: nowIso() });
    return structuredClone(q);
  }
  return api.post<Quote>(`/sourcing/quotes/${enc(quoteId)}/confirm`, { body: confirmBody(fields) });
}

export async function withdrawQuote(quoteId: string): Promise<Quote> {
  if (!API_CONFIGURED) { const { q } = findQuote(quoteId); q.status = "withdrawn"; return structuredClone(q); }
  return api.post<Quote>(`/sourcing/quotes/${enc(quoteId)}/withdraw`);
}

export async function decide(id: string, body: DecisionIn): Promise<Rfq> {
  if (!API_CONFIGURED) {
    await pause(200);
    const r = rfq(id);
    const l = r.lines.find((x) => x.id === body.rfq_line_id) ?? nf("RFQ line");
    const res = l.comparison.quotes.find((x) => x.quote_id === body.quote_id);
    const q = l.quotes.find((x) => x.id === body.quote_id) ?? nf("Quote");
    if (q.status !== "confirmed") bad("Confirm the quote's fields before choosing it");
    if (!res || !res.acceptable) bad(`This quote cannot be chosen: ${(res?.flags ?? []).filter((f) => f.severity === "block").map((f) => f.message).join("; ") || "the rules have not compared it yet (sample data)"}`);
    l.decision = { id: `dec-demo-${++db().n}`, rfq_line_id: l.id, quote_id: q.id, reason: body.reason, status: "on_order",
      expected_on: body.expected_on ?? res.arrives_on, work_order_id: null, work_order_ref: body.work_order_ref ?? null, proposal_id: null,
      decided_by: "you", decided_at: nowIso(), status_reason: null, policy_version: l.comparison.policy_version };
    if (r.lines.every((x) => x.decision)) r.status = "decided";
    return structuredClone(r);
  }
  return api.post<Rfq>(`/sourcing/rfqs/${enc(id)}/decisions`, { body });
}

export async function setDecisionStatus(rfqId: string, decisionId: string, status: "received" | "cancelled", reason?: string): Promise<void> {
  if (!API_CONFIGURED) {
    const r = rfq(rfqId);
    for (const l of r.lines) {
      if (l.decision?.id !== decisionId) continue;
      if (status === "cancelled" && !reason?.trim()) bad("Say why the decision is cancelled");
      if (status === "cancelled") { l.decision = null; if (r.status === "decided") r.status = "quoting"; }
      else l.decision = { ...l.decision, status, status_reason: reason ?? null };
    }
    return;
  }
  await api.post(`/sourcing/decisions/${enc(decisionId)}/status`, { body: { status, reason: reason || null } });
}

/** What is on order for these parts: the spares and lifecycle views show it next to the shelf count. */
export async function onOrder(catalogNumbers: string[], lineId?: string | null): Promise<OnOrderPart[]> {
  if (!API_CONFIGURED) {
    await pause(80);
    const want = new Set(catalogNumbers.map((c) => c.trim().toUpperCase().split("/")[0]));
    const items = DEMO_LINE.on_order.filter((o) => want.has(o.catalog_number.split("/")[0]) && (!lineId || o.line_id === lineId));
    const by = new Map<string, OnOrderPart>();
    for (const o of items) {
      const p = by.get(o.catalog_number) ?? { catalog_number: o.catalog_number, quantity: 0, items: [] };
      p.quantity += o.quantity;
      p.items.push(o);
      by.set(o.catalog_number, p);
    }
    return [...by.values()];
  }
  return (await api.post<{ parts: OnOrderPart[] }>("/sourcing/on-order", { body: { catalog_numbers: catalogNumbers, line_id: lineId ?? null } })).parts;
}
