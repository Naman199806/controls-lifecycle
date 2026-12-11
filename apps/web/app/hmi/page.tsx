import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { MachineIndex } from "@/features/machine-index/machine-index";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** HMI screens (brief 167): each machine with its lineside HMI setup. The bare operator view stays at /hmi/{machine}. */
export default function Page() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<SkeletonRows rows={5} label="Loading HMI screens" />}><MachineIndex kind="hmi" /></Suspense>
    </ErrorBoundary>
  );
}
