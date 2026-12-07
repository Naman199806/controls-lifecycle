"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { SparesView } from "@/features/spares/spares-view";

/** /spares. `?plant=<id>` picks the plant; in mock mode `?mock=empty|error|loading` shows the other list states. */
function FromQuery() {
  const q = useSearchParams();
  return <SparesView mock={q.get("mock")} plant={q.get("plant")} />;
}

export default function SparesPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <FromQuery />
      </Suspense>
    </ErrorBoundary>
  );
}
