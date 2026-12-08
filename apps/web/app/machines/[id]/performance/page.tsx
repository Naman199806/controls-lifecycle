"use client";
/** Machine › Performance › OEE & downtime (brief 104): this machine's KPIs, picked from its line's KPI report. */
import { Suspense } from "react";
import { MachinePage } from "@/features/machines/machine-page";
import { MachinePerformanceView } from "@/features/machines/performance-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachinePerformancePage() {
  return (
    <Suspense fallback={<SkeletonRows rows={5} />}>
      <MachinePage title="OEE & downtime" description="How this machine runs: OEE, downtime by reason and MTBF / MTTR from this line's live connection or MES exports.">
        {({ machine, line }) => <MachinePerformanceView machine={machine} line={line} />}
      </MachinePage>
    </Suspense>
  );
}
