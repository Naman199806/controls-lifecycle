"use client";
/** Machine › History (brief 143). */
import { Suspense } from "react";
import { MachineHistory } from "@/features/machines/history-view";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachineHistoryPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={6} />}>
      <MachinePage title="What has happened to this machine?" description="One timeline, newest first: stops, work orders, fixes, PLC changes and part swaps.">
        {({ machine, line }) => <MachineHistory machineId={machine.id} lineId={line.id} />}
      </MachinePage>
    </Suspense>
  );
}
