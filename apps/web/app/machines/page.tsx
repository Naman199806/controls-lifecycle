import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { MachineIndex } from "@/features/machine-index/machine-index";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** Machines (brief 167): every machine the caller can see, with search and a line filter. */
export default function Page() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<SkeletonRows rows={5} label="Loading machines" />}><MachineIndex kind="machines" /></Suspense>
    </ErrorBoundary>
  );
}
