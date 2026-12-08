"use client";
/** Machine › Maintenance & history › History (brief 104 addendum). */
import { Suspense } from "react";
import { MachineHistory } from "@/features/machines/history-view";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachineHistoryPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={6} />}>
      <MachinePage title="History" description="Everything that happened to this machine, newest first: incidents, work orders, PLC changes, lockouts and PMs done.">
        {({ machine, line }) => <MachineHistory machineId={machine.id} lineId={line.id} />}
      </MachinePage>
    </Suspense>
  );
}
