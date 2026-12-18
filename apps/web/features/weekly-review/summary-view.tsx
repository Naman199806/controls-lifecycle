"use client";
/** The one-page summary of a meeting (brief 241): who was there, what was said per item, decisions, actions (each a ticket)
 *  and how last week's actions ended. KPI figures use the shared metric components (236). Printable. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Badge, Button } from "@/components/ui/primitives";
import { getSummary, sendSummary } from "./meeting-api";
import { clock } from "./meeting-logic";
import type { Meeting, MeetingSummary } from "./meeting-types";
import { StateBadge } from "./agenda-parts";

export function SummaryView({ meeting, large, onSent }: { meeting: Meeting; large?: boolean; onSent?: () => void }) {
  const [s, setS] = useState<MeetingSummary | null>(null);
  const [sent, setSent] = useState<string | null>(meeting.summary_sent_at ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stamp = JSON.stringify([meeting.items.map((i) => [i.id, i.notes, i.spent_seconds, i.hidden]), meeting.actions.map((a) => a.id), meeting.carried.map((c) => [c.id, c.state, c.reason]), meeting.attendees, meeting.status]);
  useEffect(() => { let live = true; getSummary(meeting.id).then((x) => { if (live) setS(x); }, () => { if (live) setError("The summary could not load."); }); return () => { live = false; }; }, [meeting.id, stamp]);
  const kpis = meeting.items.find((i) => i.kind === "kpis")?.facts ?? [];
  const send = async () => {
    setBusy(true); setError("");
    try { const r = await sendSummary(meeting.id); setSent(r.sent_at); onSent?.(); }
    catch (e) { setError(e instanceof Error ? e.message : "The summary could not be sent."); }
    finally { setBusy(false); }
  };
  if (!s) return <p role="status" className="text-sm text-ink-muted">{error || "Loading the summary…"}</p>;
  const size = large ? "text-lg sm:text-xl" : "text-sm";
  const ticket = (n: string | null | undefined, id?: string | null) => (n ? (id ? <Link href={`/tickets/${encodeURIComponent(id)}`} className="underline-offset-2 hover:underline">{n}</Link> : n) : null);
  return (
    <article data-testid="summary" aria-label={s.title} className={`space-y-4 ${size}`}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-ink">{s.title}</h2>
        <Badge tone={s.final ? "success" : "accent"}>{s.final ? "Final" : "Draft: the meeting is still open"}</Badge>
      </header>
      <p><span className="font-medium">Present:</span> {s.attendees.length ? s.attendees.join(", ") : "not recorded"}</p>
      {kpis.length > 0 && (
        <ul className="flex flex-wrap gap-4" aria-label="KPIs">
          {kpis.map((k) => <li key={String(k.key)}><span className="text-ink-muted">{String(k.label)} </span><MetricValue kpi={String(k.key)} value={Number(k.value)} className="font-semibold tabular-nums" /></li>)}
        </ul>
      )}
      <section aria-label="Items"><h3 className="font-semibold text-ink">Discussed</h3>
        <ul className="mt-1 space-y-1">{s.items.map((i, n) => (
          <li key={n}><span className="font-medium">{String(i.title)}</span> <span className="text-ink-muted">({clock(Number(i.spent_seconds))}{i.over_time ? ", over time" : ""})</span>{i.notes ? `: ${String(i.notes)}` : ""}</li>))}
        </ul>
      </section>
      {s.decisions.length > 0 && <section aria-label="Decisions"><h3 className="font-semibold text-ink">Decisions</h3><ul className="mt-1 list-disc pl-5">{s.decisions.map((d) => <li key={d}>{d}</li>)}</ul></section>}
      <section aria-label="Actions"><h3 className="font-semibold text-ink">Actions</h3>
        {meeting.actions.filter((a) => a.kind === "action").length === 0 ? <p className="text-ink-muted">None.</p> : (
          <ul className="mt-1 space-y-1">{meeting.actions.filter((a) => a.kind === "action").map((a) => (
            <li key={a.id} data-action>{a.text} <span className="text-ink-muted">· {a.owner_name}{a.due_on ? ` · due ${a.due_on}` : ""} · </span>{ticket(a.ticket_number, a.ticket_id)}</li>))}
          </ul>)}
      </section>
      {meeting.carried.length > 0 && (
        <section aria-label="From last week"><h3 className="font-semibold text-ink">From last week</h3>
          <ul className="mt-1 space-y-1">{meeting.carried.map((c) => <li key={c.id}><StateBadge state={c.state} /> {c.text} <span className="text-ink-muted">· {c.owner_name}{c.reason ? ` · ${c.reason}` : ""}</span></li>)}</ul>
        </section>
      )}
      <div className="flex flex-wrap items-center gap-2 print:hidden" data-print-hide>
        <Button onClick={() => window.print()} className={large ? "h-14" : "h-11"}>Save as PDF</Button>
        {sent ? <Badge tone="success">Sent {sent.slice(0, 16).replace("T", " ")}</Badge> : (
          <Button variant="primary" disabled={busy || !s.final} onClick={send} className={large ? "h-14" : "h-11"}>{busy ? "Sending…" : "Send the summary to everyone who was there"}</Button>)}
        {!s.final && !sent && <span className="text-xs text-ink-muted">Close the meeting first: the summary is final then.</span>}
      </div>
      {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
    </article>
  );
}
