"use client";
/** Machine › Maintenance & history › Downtime log (brief 104 addendum). */
import { Suspense } from "react";
import { MachineDowntime } from "@/features/machines/downtime-view";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachineDowntimePage() {
  return (
    <Suspense fallback={<SkeletonRows rows={5} />}>
      <MachinePage title="Downtime log" description="When and why this machine stopped, from the line's MES exports and its work orders.">
        {({ machine, line }) => <MachineDowntime machine={machine} line={line} />}
      </MachinePage>
    </Suspense>
  );
}
