"use client";
/** One request for quote: send it, paste the replies, confirm, compare with fixed rules, decide. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { cancelRfq } from "./api";
import { LineComparison } from "./comparison";
import { NO_ORDERS, STATUS_STYLE, nextSteps } from "./logic";
import { QuotesIn } from "./quotes-in";
import { SendPanel } from "./send-panel";
import type { Rfq } from "./types";

export function RfqHeaderBits({ rfq }: { rfq: Rfq }) {
  const s = STATUS_STYLE[rfq.status];
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Badge tone={s.tone}>{s.label}</Badge>
      <span className="font-mono text-xs text-ink-muted">{rfq.ref}</span>
      <span className="text-xs text-ink-muted">{[rfq.line_name, rfq.machine_name, `opened ${rfq.created_at.slice(0, 10)}`].filter(Boolean).join(" · ")}</span>
    </span>
  );
}

export function RfqView({ rfq, onChanged, onReload, preset }: {
  rfq: Rfq; onChanged: (r: Rfq) => void; onReload: () => void; preset?: { supplier_id: string; text: string } | null;
}) {
  const [error, setError] = useState<unknown>(null);
  const step = nextSteps(rfq);
  const open = rfq.status !== "cancelled" && rfq.status !== "decided";
  async function cancel() {
    setError(null);
    try { onChanged(await cancelRfq(rfq.id)); } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="space-y-0.5">
          {step && <p className="text-sm font-medium text-ink">Next: {step}</p>}
          <p className="text-xs text-ink-muted">{NO_ORDERS}</p>
          {rfq.note && <p className="text-xs text-ink-muted">Note to suppliers: {rfq.note}</p>}
        </div>
        {open && <Button variant="ghost" onClick={() => void cancel()}>Cancel request</Button>}
      </Card>
      {error != null && <ErrorNotice error={error} />}
      <div className="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_28rem]">
        <div className="min-w-0 space-y-4">
          <h2 className="text-sm font-semibold text-ink">Compare and decide</h2>
          {rfq.lines.map((l) => <LineComparison key={l.id} rfq={rfq} line={l} onChanged={onReload} />)}
        </div>
        <div className="grid content-start gap-4 lg:grid-cols-2 2xl:grid-cols-1">
          {rfq.status !== "cancelled" && <SendPanel rfq={rfq} onChanged={onChanged} />}
          {open && <QuotesIn rfq={rfq} onChanged={onReload} preset={preset} />}
        </div>
      </div>
    </div>
  );
}
