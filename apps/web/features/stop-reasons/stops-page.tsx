"use client";
/** /floor/stops: ?m=<machine> or ?l=<line>. Without one, the machines scanned on this phone (works offline). */
import { BarePage } from "@/components/shell/bare-page";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { recentCards } from "../floor/idb";
import { BigLink } from "../floor/ui";
import { StopReasonsView } from "./stops-view";

function Choose() {
  const { t } = useT();
  const recent = useLoad(() => recentCards(), []);
  return (
    <div className="space-y-4" data-testid="stops-choose">
      <h1 className="text-2xl font-bold text-ink">{t("stops.title")}</h1>
      <p className="text-base text-ink-muted">{t("stops.choose")}</p>
      <BigLink href="/floor" tone="primary">{t("stops.scan")}</BigLink>
      {(recent.data?.length ?? 0) > 0 && (
        <ul className="space-y-2" aria-label={t("stops.scanned")}>
          {recent.data!.map((c) => <li key={c.card.machine.id}><BigLink href={`/floor/stops?m=${encodeURIComponent(c.card.machine.id)}`} className="w-full justify-start">{c.card.machine.name}</BigLink></li>)}
        </ul>
      )}
    </div>
  );
}

function Inner() {
  const p = useSearchParams();
  const m = p.get("m");
  const l = p.get("l");
  return <main data-bare-page className="min-h-screen bg-canvas px-4 py-4"><BarePage /><div className="mx-auto max-w-3xl">{m || l ? <StopReasonsView machineId={m} lineId={m ? null : l} /> : <Choose />}</div></main>;
}

export function StopsPage() {
  return <ErrorBoundary><Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Inner /></Suspense></ErrorBoundary>;
}
