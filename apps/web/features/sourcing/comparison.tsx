"use client";
/**
 * One part of the RFQ: the quotes as rules.sourcing compared them (cheapest acceptable, fastest acceptable, risk flags
 * with their sources), confirm an extracted quote, choose one (only if the rules call it acceptable) and say why.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Field, Input, Table, Td, Th, cx } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { OFFLINE_RULES, confirmQuote, decide, setDecisionStatus, withdrawQuote } from "./api";
import {
  AI_LABEL, CONDITION_LABEL, RULE_LABEL, SEVERITY_TONE, confirmBody, flagSummary, formatMoney, picksFor, quoteRowState,
  sortQuotes, type RowState,
} from "./logic";
import { QuoteFieldInputs } from "./quotes-in";
import type { Quote, QuoteFields, QuoteResult, Rfq, RfqLine } from "./types";
import { PartChip } from "@/components/parts/part-chip";

type Open = { kind: "confirm" | "choose"; quoteId: string } | null;

function Flags({ r }: { r: QuoteResult }) {
  const f = flagSummary(r);
  if (f.length === 0) return <span className="text-xs text-ink-faint">No flags</span>;
  return (
    <ul className="space-y-1">
      {f.map((x) => (
        <li key={x.code} className="text-xs">
          <Badge tone={SEVERITY_TONE[x.severity]}>{x.severity === "block" ? "Blocks" : x.severity === "warn" ? "Risk" : "Note"}</Badge>{" "}
          <span className="text-ink">{x.message}</span>
          <details className="inline text-ink-faint"><summary className="ml-1 inline cursor-pointer underline underline-offset-2">source</summary><span className="block">{x.source}</span></details>
        </li>
      ))}
    </ul>
  );
}

function StateBadge({ s, picks }: { s: RowState; picks: string[] }) {
  return (
    <span className="flex flex-wrap gap-1">
      {picks.map((p) => <Badge key={p} tone="success">{p}</Badge>)}
      {s === "needs_confirm" && <Badge tone="info">{AI_LABEL}</Badge>}
      {s === "blocked" && <Badge tone="danger">Cannot be chosen</Badge>}
      {s === "chosen" && <Badge tone="success">Chosen</Badge>}
      {s === "withdrawn" && <Badge>Withdrawn</Badge>}
    </span>
  );
}

function rowParts({ r, q, line, setOpen, chosen }: { r: QuoteResult; q: Quote | undefined; line: RfqLine; setOpen: (o: Open) => void; chosen: string | null }) {
  const s = quoteRowState(r, q?.status ?? "confirmed", chosen);
  const picks = picksFor(line.comparison, r.quote_id);
  const actions = (
    <div className="flex flex-wrap gap-1.5">
      {s === "needs_confirm" && <Button size="sm" variant="primary" onClick={() => setOpen({ kind: "confirm", quoteId: r.quote_id })}>Confirm fields</Button>}
      {s === "choosable" && <Button size="sm" variant={picks.length ? "primary" : "secondary"} onClick={() => setOpen({ kind: "choose", quoteId: r.quote_id })}>Choose</Button>}
      {q && q.status === "confirmed" && s !== "chosen" && s !== "other_chosen" && <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "confirm", quoteId: r.quote_id })}>Edit</Button>}
    </div>
  );
  return { s, picks, actions };
}

export function LineComparison({ rfq, line, onChanged }: { rfq: Rfq; line: RfqLine; onChanged: () => void }) {
  const [open, setOpen] = useState<Open>(null);
  const chosen = line.decision?.quote_id ?? null;
  const byId = new Map(line.quotes.map((q) => [q.id, q]));
  const rows = sortQuotes(line.comparison);
  const req = line.comparison.requirement;
  const closed = rfq.status === "cancelled";

  return (
    <Card aria-label={`Quotes for ${line.catalog_number}`}>
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div>
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink">
            <PartChip catalog={line.catalog_number} />
            <span className="tabular-nums">× {line.quantity}</span>
            {line.safety_part && <Badge tone="danger">Safety part</Badge>}
          </h3>
          <p className="text-xs text-ink-muted">
            {[line.manufacturer, line.description, line.need_by ? `need by ${line.need_by}` : null,
              `accepts ${line.conditions_allowed.map((c) => CONDITION_LABEL[c].toLowerCase()).join(", ")}`].filter(Boolean).join(" · ")}
          </p>
        </div>
        <span className="text-xs text-ink-muted"><Badge tone="info">{RULE_LABEL}</Badge> rules.sourcing {line.comparison.policy_version}</span>
      </div>
      {line.decision && <DecisionBox rfq={rfq} line={line} onChanged={onChanged} />}
      {rows.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No quotes yet. Paste a supplier&apos;s reply above.</p> : (
        <>
          <Table className="hidden md:table">
            <thead><tr><Th>Supplier</Th><Th>Condition</Th><Th className="text-right">Unit</Th><Th className="text-right">Total ({req.quantity})</Th><Th>Arrives</Th><Th>Warranty</Th><Th>Flags</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const q = byId.get(r.quote_id);
                const { s, picks, actions } = rowParts({ r, q, line, setOpen, chosen });
                return (
                  <tr key={r.quote_id} className={cx("align-top", s === "chosen" && "bg-success-soft", (s === "blocked" || s === "other_chosen") && "text-ink-muted")}>
                    <Td>
                      <span className="block font-medium text-ink">{r.supplier_name}</span>
                      <span className="mt-0.5 flex flex-wrap gap-1">{r.authorized ? <Badge tone="success">Authorized</Badge> : <Badge>Independent</Badge>}<StateBadge s={s} picks={picks} /></span>
                    </Td>
                    <Td>{r.condition ? CONDITION_LABEL[r.condition] : "Not stated"}</Td>
                    <Td className="whitespace-nowrap text-right tabular-nums">{formatMoney(r.unit_price, r.currency)}</Td>
                    <Td className="whitespace-nowrap text-right font-medium tabular-nums">{formatMoney(r.total_price, r.currency)}</Td>
                    <Td className="whitespace-nowrap tabular-nums">{r.arrives_on ?? "Unknown"}{r.lead_time_days != null && <span className="block text-xs text-ink-muted">{r.lead_time_days} days</span>}</Td>
                    <Td className="tabular-nums">{r.warranty_months ? `${r.warranty_months} mo` : "None"}</Td>
                    <Td className="max-w-md"><Flags r={r} /></Td>
                    <Td>{!closed && actions}</Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          <ul className="divide-y divide-line md:hidden">
            {rows.map((r) => {
              const q = byId.get(r.quote_id);
              const { s, picks, actions } = rowParts({ r, q, line, setOpen, chosen });
              return (
                <li key={r.quote_id} className={cx("space-y-1.5 px-4 py-3", s === "chosen" && "bg-success-soft")}>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-sm font-semibold text-ink">{r.supplier_name}</span>
                    {r.authorized ? <Badge tone="success">Authorized</Badge> : <Badge>Independent</Badge>}
                    <StateBadge s={s} picks={picks} />
                  </div>
                  <p className="text-sm tabular-nums text-ink">{formatMoney(r.total_price, r.currency)} <span className="text-xs text-ink-muted">({formatMoney(r.unit_price, r.currency)} each)</span></p>
                  <p className="text-xs text-ink-muted">{r.condition ? CONDITION_LABEL[r.condition] : "Condition not stated"} · arrives {r.arrives_on ?? "unknown"} · warranty {r.warranty_months ? `${r.warranty_months} months` : "none"}</p>
                  <Flags r={r} />
                  {!closed && actions}
                </li>
              );
            })}
          </ul>
        </>
      )}
      {open && byId.get(open.quoteId) && (
        <div className="border-t border-line bg-surface-sunken px-4 py-3">
          {open.kind === "confirm"
            ? <ConfirmForm q={byId.get(open.quoteId)!} onDone={() => { setOpen(null); onChanged(); }} onCancel={() => setOpen(null)} />
            : <ChooseForm rfq={rfq} line={line} r={line.comparison.quotes.find((x) => x.quote_id === open.quoteId)!} onDone={() => { setOpen(null); onChanged(); }} onCancel={() => setOpen(null)} />}
        </div>
      )}
      {(line.comparison.notes.length > 0 || !API_CONFIGURED) && (
        <div className="space-y-1 border-t border-line px-4 py-2 text-xs text-ink-muted">
          {line.comparison.notes.map((n) => <p key={n}>{n}</p>)}
          {!API_CONFIGURED && <p>{OFFLINE_RULES}</p>}
        </div>
      )}
    </Card>
  );
}

function ConfirmForm({ q, onDone, onCancel }: { q: Quote; onDone: () => void; onCancel: () => void }) {
  const [v, setV] = useState<QuoteFields>(() => confirmBody(q));
  const [error, setError] = useState<unknown>(null);
  async function save() {
    setError(null);
    try { await confirmQuote(q.id, v); onDone(); } catch (e) { setError(e); }
  }
  async function withdraw() {
    setError(null);
    try { await withdrawQuote(q.id); onDone(); } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-3" aria-label={`Confirm the quote from ${q.supplier_name}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold text-ink">Check the quote from {q.supplier_name}</h4>
        {q.ai_label && <Badge tone="info">{q.ai_label}</Badge>}
      </div>
      <p className="text-xs text-ink-muted">Compare each field with the supplier&apos;s words and correct anything wrong. Only confirmed quotes are compared.</p>
      <QuoteFieldInputs v={v} onChange={setV} cited={Object.keys(q.cited).length ? q.cited : undefined} />
      {q.source_text && (
        <details>
          <summary className="cursor-pointer text-xs text-ink-muted">The full reply</summary>
          <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded-md bg-surface p-3 font-sans text-xs text-ink">{q.source_text}</pre>
        </details>
      )}
      {error != null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={() => void save()}>Confirm quote</Button>
        <Button onClick={onCancel}>Cancel</Button>
        <Button variant="ghost" onClick={() => void withdraw()}>Withdraw quote</Button>
      </div>
    </div>
  );
}

function ChooseForm({ rfq, line, r, onDone, onCancel }: { rfq: Rfq; line: RfqLine; r: QuoteResult; onDone: () => void; onCancel: () => void }) {
  const picks = picksFor(line.comparison, r.quote_id);
  const [reason, setReason] = useState(picks.length ? `${picks.join(" and ")}` : "");
  const [wo, setWo] = useState("");
  const [expected, setExpected] = useState(r.arrives_on ?? "");
  const [error, setError] = useState<unknown>(null);
  const warns = r.flags.filter((f) => f.severity === "warn");
  async function save() {
    setError(null);
    if (!reason.trim()) { setError(new Error("Say why you chose this quote.")); return; }
    try {
      await decide(rfq.id, { rfq_line_id: line.id, quote_id: r.quote_id, reason: reason.trim(), work_order_ref: wo.trim() || null, expected_on: expected || null });
      onDone();
    } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-3" aria-label={`Choose the quote from ${r.supplier_name}`}>
      <h4 className="text-sm font-semibold text-ink">Choose {r.supplier_name}: {formatMoney(r.total_price, r.currency)}</h4>
      {warns.length > 0 && <p className="text-xs text-ink">You are choosing a quote with {warns.length} risk flag{warns.length === 1 ? "" : "s"}: {warns.map((w) => w.message).join(" ")}</p>}
      <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
        <Field label="Why this quote">
          <Input value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} placeholder="Cheapest with a warranty, arrives in time" />
        </Field>
        <Field label="Work order" hint="Optional, your CMMS number"><Input value={wo} maxLength={100} onChange={(e) => setWo(e.target.value)} placeholder="WO-4471" /></Field>
        <Field label="Expected"><Input type="date" value={expected} onChange={(e) => setExpected(e.target.value)} /></Field>
      </div>
      <p className="text-xs text-ink-muted">This records your decision. You place the order through your own purchasing; Racklore does not.</p>
      {error != null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={() => void save()}>Record decision</Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

function DecisionBox({ rfq, line, onChanged }: { rfq: Rfq; line: RfqLine; onChanged: () => void }) {
  const d = line.decision!;
  const q = line.quotes.find((x) => x.id === d.quote_id);
  const [why, setWhy] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function set(status: "received" | "cancelled") {
    setError(null);
    try { await setDecisionStatus(rfq.id, d.id, status, status === "cancelled" ? why : undefined); onChanged(); } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-2 border-b border-line bg-success-soft px-4 py-3" aria-label="Decision">
      <p className="flex flex-wrap items-center gap-2 text-sm text-ink">
        <Badge tone={d.status === "received" ? "success" : "info"}>{d.status === "received" ? "Received" : "On order"}</Badge>
        <span className="font-medium">{q?.supplier_name ?? "Chosen quote"}</span>
        {d.expected_on && d.status === "on_order" && <span className="text-xs text-ink-muted">expected {d.expected_on}</span>}
        {d.work_order_ref && <span className="text-xs text-ink-muted">· {d.work_order_ref}</span>}
      </p>
      <p className="text-sm text-ink">“{d.reason}”</p>
      <p className="text-xs text-ink-muted">Decided {d.decided_at.slice(0, 10)}{d.decided_by && d.decided_by !== "you" ? "" : " by you"} · rules.sourcing {d.policy_version}</p>
      {d.status === "on_order" && (
        <div className="flex flex-wrap items-end gap-2">
          <Button size="sm" onClick={() => void set("received")}>Mark received</Button>
          {cancelling ? (
            <>
              <Field label="Why cancel"><Input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Supplier sold it elsewhere" /></Field>
              <Button size="sm" variant="danger" onClick={() => void set("cancelled")}>Cancel decision</Button>
            </>
          ) : <Button size="sm" variant="ghost" onClick={() => setCancelling(true)}>Cancel decision</Button>}
        </div>
      )}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}
