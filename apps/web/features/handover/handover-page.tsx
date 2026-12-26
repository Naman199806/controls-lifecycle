"use client";
/** Line › Handover (brief 289): draft the handover for the shift that just ended from the line's own records, edit
 *  and sign it, and find earlier ones. Phone first: one column at 390, nothing wider than the screen. */
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Input, PageHeader } from "@/components/ui/primitives";
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { useT } from "@/lib/i18n/use-locale";
import { buildHandover, listHandovers, waitingHandovers } from "./api";
import { HandoverCard } from "./handover-card";
import { defaultWindow, handoverHref, statusText, waitingText, windowText } from "./logic";
import type { Handover } from "./types";

export function HandoverPage({ lineId, lineName }: { lineId: string; lineName: string }) {
  const { t, locale } = useT();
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

  const areas = useLineArea(lineId);
  const scopeText = useScopeText();
  const { scope } = areas;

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
      <PageHeader eyebrow={lineName} title={t("handover.title")}
        description={t("handover.desc")}
        actions={<>{!API_CONFIGURED && <Badge tone="info">{t("handover.sample")}</Badge>}<Button variant="primary" className="min-h-11" disabled={building} onClick={draft}>{t("handover.draft")}</Button></>} />
      <LineTabs lineId={lineId} />
      <AreaFilter state={areas} />
      {(waiting.data ?? []).map((w) => (
        <p key={w.id} role="status" className={`mb-3 rounded-md border px-3 py-2 text-sm ${w.overdue ? "border-danger bg-danger-soft text-ink" : "border-accent bg-accent-soft text-ink"}`}>
          {t("handover.waiting_for", { shift: w.shift_name, name: w.signed_name ?? "", waiting: waitingText(w, t) })}
        </p>
      ))}
      {error != null && <ErrorNotice error={error} />}
      <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
        <div className="min-w-0">
          {building ? <SkeletonRows rows={6} label={t("handover.drafting")} />
            : shown ? <HandoverCard key={shown.id} onChange={changed} only={scope ? scopeText(scope) : null}
                h={scope ? { ...shown, items: shown.items.filter((i) => scope.holds((i as { machine_id?: string | null }).machine_id)) } : shown} />
            : list.error != null ? <ErrorNotice error={list.error} />
            : !list.data ? <SkeletonRows rows={6} label={t("handover.loading")} />
            : <EmptyState title={t("handover.none")} body={t(query ? "handover.no_match" : "handover.draft_one")} />}
        </div>
        <aside className="space-y-3">
          <Card>
            <CardHeader title={t("handover.history")} />
            <form role="search" className="flex gap-2 px-4 py-3" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); setOverride(null); }}>
              <Input type="search" aria-label={t("handover.search_aria")} placeholder={t("handover.search_ph")} value={q} onChange={(e) => setQ(e.target.value)} className="h-11" />
              <Button type="submit" className="min-h-11">{t("handover.search")}</Button>
            </form>
            {items.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">{t("handover.none_yet")}</p> : (
              <ul className="divide-y divide-line">
                {items.map((h) => (
                  <li key={h.id}>
                    <a href={handoverHref(lineId, h.id)} aria-current={h.id === shown?.id ? "page" : undefined}
                      onClick={(e) => { e.preventDefault(); setOverride(null); router.replace(handoverHref(lineId, h.id)); }}
                      className="block min-h-11 px-4 py-2 text-sm hover:bg-surface-sunken">
                      <span className="font-medium text-ink">{t("handover.shift", { shift: h.shift_name })}</span>
                      <span className="block text-xs text-ink-muted">{windowText(h, t, locale)} · {statusText(h.status, t)}</span>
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
