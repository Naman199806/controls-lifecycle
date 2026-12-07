"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { AlertsView } from "@/features/alerts/alerts-view";

/** /alerts. In mock mode `?mock=empty|error|loading` shows the other list states. */
function FromQuery() {
  const q = useSearchParams();
  return <AlertsView mock={q.get("mock")} />;
}

export default function AlertsPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <FromQuery />
      </Suspense>
    </ErrorBoundary>
  );
}
