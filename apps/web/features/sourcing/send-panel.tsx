"use client";
/** Send: the RFQ text per supplier for the buyer's own mail (mailto + copy). Racklore sends nothing itself. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getMessages, markSent } from "./api";
import { sentLabel } from "./logic";
import type { Channel, Rfq, RfqMessage } from "./types";

const LINK = "inline-flex h-10 items-center justify-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken focus:outline-none focus:ring-2 focus:ring-accent md:h-9";

function MessageRow({ m, rfq, onChanged }: { m: RfqMessage; rfq: Rfq; onChanged: (r: Rfq) => void }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const rec = rfq.recipients.find((x) => x.supplier_id === m.supplier_id);
  const sent = rec?.sent_at ?? null;
  const closed = rfq.status === "cancelled";

  async function copy() {
    try {
      await navigator.clipboard.writeText(`${m.subject}\n\n${m.body}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard unavailable: the text is shown below */ }
  }
  async function mark(channel: Channel) {
    setError(null);
    try { onChanged(await markSent(rfq.id, m.supplier_id, channel)); } catch (e) { setError(e); }
  }

  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-sm font-semibold text-ink">{m.supplier_name}</span>
        <span className="text-xs text-ink-muted">{m.to ?? "No e-mail on file"}</span>
        <Badge tone={sent ? "success" : "neutral"}>{sentLabel({ sent_at: sent, channel: rec?.channel ?? null })}</Badge>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {m.mailto && !closed && <a className={LINK} href={m.mailto} onClick={() => { if (!sent) void mark("email"); }}>Open in my mail</a>}
        <Button onClick={() => void copy()}>{copied ? "Copied" : "Copy text"}</Button>
        {!sent && !closed && <Button variant="ghost" onClick={() => void mark(m.mailto ? "email" : "copy")}>Mark sent</Button>}
        {!sent && !closed && !m.to && <Button variant="ghost" onClick={() => void mark("phone")}>Asked by phone</Button>}
      </div>
      <details>
        <summary className="cursor-pointer text-xs text-ink-muted">Show the text</summary>
        <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-surface-sunken p-3 font-sans text-xs text-ink">{`Subject: ${m.subject}\n\n${m.body}`}</pre>
      </details>
      {error != null && <ErrorNotice error={error} />}
    </li>
  );
}

export function SendPanel({ rfq, onChanged }: { rfq: Rfq; onChanged: (r: Rfq) => void }) {
  const { data, error } = useLoad(() => getMessages(rfq.id), [rfq.id, rfq.recipients.length]);
  const sent = rfq.recipients.filter((r) => r.sent_at).length;
  return (
    <Card aria-label="Send the request">
      <CardHeader title={`Send the request (${sent} of ${rfq.recipients.length} sent)`}
        subtitle="Send from your own mail, then mark it sent. Racklore sends no e-mail itself." />
      {error != null ? <div className="p-4"><ErrorNotice error={error} /></div>
        : !data ? <div className="p-4"><SkeletonRows rows={2} label="Loading the request text" /></div>
          : <ul className="divide-y divide-line">{data.map((m) => <MessageRow key={m.supplier_id} m={m} rfq={rfq} onChanged={onChanged} />)}</ul>}
    </Card>
  );
}
