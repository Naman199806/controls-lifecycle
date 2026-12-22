"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { CaptureView } from "@/features/capture/capture-view";
import { FloorMode } from "@/features/floor-mode/floor-mode";

/** ?plant=&line= preselect the save target (onboarding links here with both). */
function CaptureFromQuery() {
  const q = useSearchParams();
  return <CaptureView initialPlantId={q.get("plant") ?? undefined} initialLineId={q.get("line") ?? undefined} />;
}

export default function Page() {
  return (
    <ErrorBoundary>
      <FloorMode>
        <Suspense fallback={null}>
          <CaptureFromQuery />
        </Suspense>
      </FloorMode>
    </ErrorBoundary>
  );
}
