"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { RoiCalculator } from "@/features/roi/roi-calculator";

/** /roi?line=<id>: downtime cost and ROI, prefilled from the line's own downtime data (brief 134). */
function FromQuery() {
  const q = useSearchParams();
  return <RoiCalculator lineId={q.get("line")} />;
}

export default function RoiPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <FromQuery />
      </Suspense>
    </ErrorBoundary>
  );
}
