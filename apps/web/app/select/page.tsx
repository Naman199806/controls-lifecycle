"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { SelectionView } from "@/features/selection/selection-view";

/** /select: part and sensor selection. In mock mode `?mock=error|loading` shows the other states. */
function FromQuery() {
  const q = useSearchParams();
  return <SelectionView mock={q.get("mock")} />;
}

export default function SelectPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <FromQuery />
      </Suspense>
    </ErrorBoundary>
  );
}
