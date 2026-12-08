import { test } from "node:test";
import assert from "node:assert/strict";
import {
  confirmBody, flagSummary, formatMoney, getQuotesHref, nextSteps, onOrderText, picksFor, quoteRowState, readRfqPrefill,
  rfqLineFromPrefill, sentLabel, sortQuotes, splitLines, validateRfq,
} from "./logic";
import type { Comparison, Quote, QuoteResult, Rfq } from "./types";

const res = (o: Partial<QuoteResult>): QuoteResult => ({
  quote_id: "q", supplier_id: "s", supplier_name: "S", authorized: false, acceptable: true, flags: [], condition: "new",
  unit_price: "10", currency: "USD", total_price: "20.00", lead_time_days: 5, arrives_on: "2026-12-13",
  meets_need_by: true, warranty_months: 12, ...o,
});
const cmp = (quotes: QuoteResult[], o: Partial<Comparison> = {}): Comparison => ({
  requirement: { catalog_number: "1756-L61/B", manufacturer: null, quantity: 2, need_by: null, conditions_allowed: ["new"],
    safety_part: false, currency: "USD" },
  quotes, cheapest_acceptable: null, fastest_acceptable: null, notes: [], policy_version: "sourcing-1.0", notice: "", ...o,
});

test("get quotes link carries the part, line and where it was clicked", () => {
  const href = getQuotesHref({ catalog: "1756-L61/B", line: "line 1", qty: 2, from: "spares", manufacturer: "Rockwell Automation", safety: true });
  assert.equal(href, "/sourcing/new?line=line+1&catalog=1756-L61%2FB&qty=2&manufacturer=Rockwell+Automation&from=spares&safety=1");
  assert.equal(getQuotesHref({ catalog: "X" }), "/sourcing/new?catalog=X");
});

test("prefill reads and cleans the query; unknown sources and bad quantities are dropped", () => {
  const q = new URLSearchParams("line=L1&catalog=%201756-L61/B%20&qty=3&from=spares&safety=1&machine=M1&device=D1&manufacturer=Siemens");
  const p = readRfqPrefill((k) => q.get(k));
  assert.deepEqual(p, { line: "L1", machine: "M1", device: "D1", catalog: "1756-L61/B", qty: 3, from: "spares",
    manufacturer: "Siemens", safety: true });
  const bad = new URLSearchParams("qty=-4&from=hacker");
  const b = readRfqPrefill((k) => bad.get(k));
  assert.equal(b.qty, 1);
  assert.equal(b.from, null);
  const line = rfqLineFromPrefill(p, "2026-12-08");
  assert.equal(line.catalog_number, "1756-L61/B");
  assert.equal(line.need_by, "2026-12-22");                  // two weeks out by default
  assert.deepEqual(line.conditions_allowed, ["new"]);        // a safety part starts as new only
  assert.equal(rfqLineFromPrefill({ ...p, safety: false }, "2026-12-08").conditions_allowed.length, 3);
});

test("validate the RFQ form before sending it to the API", () => {
  const ok = { line_id: "L", machine_id: null, title: null, currency: "USD", note: null, source: null, source_ref: null,
    supplier_ids: ["s"], lines: [{ catalog_number: "X", quantity: 1, need_by: null, conditions_allowed: ["new" as const],
      safety_part: false, manufacturer: null, description: null, device_id: null }] };
  assert.deepEqual(validateRfq(ok), []);
  assert.deepEqual(validateRfq({ ...ok, line_id: "", supplier_ids: [] }), ["Pick a line.", "Pick at least one supplier."]);
  assert.deepEqual(validateRfq({ ...ok, lines: [{ ...ok.lines[0], catalog_number: " ", conditions_allowed: [] }] }),
    ["Part 1: enter a catalog number.", "Part 1: allow at least one condition."]);
});

test("money and on order text", () => {
  assert.equal(formatMoney("1240.5", "USD"), "1,240.50 USD");
  assert.equal(formatMoney(null, "USD"), "No price");
  assert.equal(onOrderText([{ quantity: 2, supplier_name: "Phoenix", expected_on: "2026-12-22" } as never]), "2 on order · Phoenix · expected 2026-12-22");
  assert.equal(onOrderText([{ quantity: 1, supplier_name: "A", expected_on: null } as never, { quantity: 3, supplier_name: "B", expected_on: null } as never]), "4 on order from 2 suppliers");
  assert.equal(onOrderText([]), null);
});

test("picks and row state come from the rules' comparison only", () => {
  const c = cmp([res({ quote_id: "a" }), res({ quote_id: "b", acceptable: false, flags: [{ code: "no_warranty", severity: "block", message: "No warranty", source: "x" }] })],
    { cheapest_acceptable: "a", fastest_acceptable: "a" });
  assert.deepEqual(picksFor(c, "a"), ["Cheapest acceptable", "Fastest acceptable"]);
  assert.deepEqual(picksFor(c, "b"), []);
  assert.equal(quoteRowState(c.quotes[1], "confirmed", null), "blocked");
  assert.equal(quoteRowState(c.quotes[0], "extracted", null), "needs_confirm");
  assert.equal(quoteRowState(c.quotes[0], "confirmed", null), "choosable");
  assert.equal(quoteRowState(c.quotes[0], "confirmed", "a"), "chosen");
  assert.equal(quoteRowState(c.quotes[0], "confirmed", "zzz"), "other_chosen");
});

test("flags: blocking first, then warnings, info last", () => {
  const f = flagSummary(res({ flags: [
    { code: "lead_time_unknown", severity: "info", message: "i", source: "" },
    { code: "grey_market", severity: "warn", message: "w", source: "" },
    { code: "no_warranty", severity: "block", message: "b", source: "" }] }));
  assert.deepEqual(f.map((x) => x.code), ["no_warranty", "grey_market", "lead_time_unknown"]);
});

test("quotes sort: picks first, then acceptable by total price, blocked last", () => {
  const c = cmp([res({ quote_id: "x", acceptable: false, total_price: "1.00" }), res({ quote_id: "y", total_price: "50.00" }),
    res({ quote_id: "z", total_price: "30.00" })], { cheapest_acceptable: "z", fastest_acceptable: "y" });
  assert.deepEqual(sortQuotes(c).map((q) => q.quote_id), ["z", "y", "x"]);
});

test("confirm body keeps the person's values and drops empty strings", () => {
  const q = { catalog_number: "1756-L61/B", condition: "refurbished", unit_price: "1240", currency: "usd", quantity_available: null,
    lead_time_days: 14, warranty_months: 24, traceable: true, valid_until: "" } as unknown as Quote;
  assert.deepEqual(confirmBody(q), { catalog_number: "1756-L61/B", condition: "refurbished", unit_price: "1240", currency: "USD",
    quantity_available: null, lead_time_days: 14, warranty_months: 24, traceable: true, valid_until: null });
});

test("sent label and next steps", () => {
  assert.equal(sentLabel({ sent_at: null, channel: null } as never), "Not sent yet");
  assert.equal(sentLabel({ sent_at: "2026-12-08T09:30:00Z", channel: "email" } as never), "Sent 2026-12-08 by email");
  const rfq = { status: "draft", recipients: [{ sent_at: null }], lines: [{ quotes: [], decision: null }] } as unknown as Rfq;
  assert.equal(nextSteps(rfq), "Send the RFQ to your suppliers from your own mail, then mark each one sent.");
  const q = { ...rfq, status: "quoting", recipients: [{ sent_at: "x" }], lines: [{ quotes: [{ status: "extracted" }], decision: null }] } as unknown as Rfq;
  assert.equal(nextSteps(q), "Confirm 1 extracted quote against the supplier's words.");
  const d = { ...rfq, status: "decided" } as unknown as Rfq;
  assert.match(nextSteps(d)!, /Buy through your own purchasing/);
});

test("split pasted lines into parts: catalog number and optional quantity", () => {
  assert.deepEqual(splitLines("1756-L61/B x2\n440R-S12R2\n\n1769-L33ER, 3"), [
    { catalog: "1756-L61/B", qty: 2 }, { catalog: "440R-S12R2", qty: 1 }, { catalog: "1769-L33ER", qty: 3 }]);
});
