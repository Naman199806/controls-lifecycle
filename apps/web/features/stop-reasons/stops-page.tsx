"use client";
/** /floor/stops: ?m=<machine> or ?l=<line>. Without one, the machines scanned on this phone (works offline). */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { useLoad } from "@/features/plants/use-load";
import { recentCards } from "../floor/idb";
import { BigLink } from "../floor/ui";
import { StopReasonsView } from "./stops-view";

function Choose() {
  const recent = useLoad(() => recentCards(), []);
  return (
    <div className="space-y-4" data-testid="stops-choose">
      <h1 className="text-2xl font-bold text-ink">Stops that need a reason</h1>
      <p className="text-base text-ink-muted">Scan a machine to see its stops.</p>
      <BigLink href="/floor" tone="primary">Scan a machine</BigLink>
      {(recent.data?.length ?? 0) > 0 && (
        <ul className="space-y-2" aria-label="Machines scanned on this phone">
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
  return <main data-bare-page className="min-h-screen bg-canvas px-4 py-4"><div className="mx-auto max-w-3xl">{m || l ? <StopReasonsView machineId={m} lineId={m ? null : l} /> : <Choose />}</div></main>;
}

export function StopsPage() {
  return <ErrorBoundary><Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas" />}><Inner /></Suspense></ErrorBoundary>;
}
