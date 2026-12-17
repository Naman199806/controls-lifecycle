"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TuneView } from "@/features/alerts/tune-view";
import { tuneTarget } from "@/features/alerts/quality-logic";

/** /alerts/settings?kind=&line=: the "tune this rule" destination (brief 240). */
function FromQuery() {
  const t = tuneTarget(useSearchParams());
  return <TuneView initialKind={t.kind} initialLine={t.line} />;
}

export default function AlertSettingsPage() {
  return <ErrorBoundary><Suspense fallback={null}><FromQuery /></Suspense></ErrorBoundary>;
}
