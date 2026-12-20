"use client";
/** Line › Handover (brief 289): draft the handover for the shift that just ended from the line's own records, edit
 *  and sign it, and find earlier ones. Phone first: one column at 390, nothing wider than the screen. */
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Input, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { buildHandover, listHandovers, waitingHandovers } from "./api";
import { HandoverCard } from "./handover-card";
import { defaultWindow, handoverHref, statusText, waitingText, windowText } from "./logic";
import type { Handover } from "./types";

export function HandoverPage({ lineId, lineName }: { lineId: string; lineName: string }) {
  const router = useRouter();
  const wanted = useSearchParams().get("id");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const list = useLoad(() => listHandovers(lineId, { q: query }), [lineId, query]);
  const waiting = useLoad(() => waitingHandovers(lineId), [lineId]);
  const [override, setOverride] = useState<Handover | null>(null);
  const [building, setBuilding] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const items = list.data?.items ?? [];
  const shown = override && (!wanted || override.id === wanted) ? override : items.find((h) => h.id === wanted) ?? (query ? null : items[0] ?? null);

  async function draft() {
    setBuilding(true);
    setError(null);
    try {
      const h = await buildHandover(lineId, defaultWindow(new Date()));
      setOverride(h);
      router.replace(handoverHref(lineId, h.id));
      list.reload();
      waiting.reload();
    } catch (e) { setError(e); } finally { setBuilding(false); }
  }
  const changed = (h: Handover) => { setOverride(h); list.reload(); waiting.reload(); };

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader eyebrow={lineName} title="Shift handover"
        description="Drafted from the shift's own stops, alarms, work orders and fixes. Every line links to its source."
        actions={<>{!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}<Button variant="primary" className="min-h-11" disabled={building} onClick={draft}>Draft handover for the last shift</Button></>} />
      <LineTabs lineId={lineId} />
      {(waiting.data ?? []).map((w) => (
        <p key={w.id} role="status" className={`mb-3 rounded-md border px-3 py-2 text-sm ${w.overdue ? "border-danger bg-danger-soft text-ink" : "border-accent bg-accent-soft text-ink"}`}>
          Shift {w.shift_name}, signed by {w.signed_name}: {waitingText(w)} for the incoming lead.
        </p>
      ))}
      {error != null && <ErrorNotice error={error} />}
      <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
        <div className="min-w-0">
          {building ? <SkeletonRows rows={6} label="Drafting the handover" />
            : shown ? <HandoverCard key={shown.id} h={shown} onChange={changed} />
            : list.error != null ? <ErrorNotice error={list.error} />
            : !list.data ? <SkeletonRows rows={6} label="Loading handovers" />
            : <EmptyState title="No handover yet" body={query ? "No handover matches that search." : "Draft one for the shift that just ended."} />}
        </div>
        <aside className="space-y-3">
          <Card>
            <CardHeader title="History" />
            <form role="search" className="flex gap-2 px-4 py-3" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); setOverride(null); }}>
              <Input type="search" aria-label="Search handovers" placeholder="Search, e.g. capper" value={q} onChange={(e) => setQ(e.target.value)} className="h-11" />
              <Button type="submit" className="min-h-11">Search</Button>
            </form>
            {items.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">None yet.</p> : (
              <ul className="divide-y divide-line">
                {items.map((h) => (
                  <li key={h.id}>
                    <a href={handoverHref(lineId, h.id)} aria-current={h.id === shown?.id ? "page" : undefined}
                      onClick={(e) => { e.preventDefault(); setOverride(null); router.replace(handoverHref(lineId, h.id)); }}
                      className="block min-h-11 px-4 py-2 text-sm hover:bg-surface-sunken">
                      <span className="font-medium text-ink">Shift {h.shift_name}</span>
                      <span className="block text-xs text-ink-muted">{windowText(h)} · {statusText(h.status)}</span>
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </aside>
      </div>
    </div>
  );
}
