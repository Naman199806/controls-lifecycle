"use client";
/** Machine › Maintenance › PM plan (brief 104): the PM optimiser narrowed to this machine (it moved here from the line). */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Badge } from "@/components/ui/primitives";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { pmView } from "@/features/pm/logic";
import { PmLineView } from "@/features/pm/pm-view";
import { UsagePanel } from "@/features/usage-meters/usage-panel";
import { API_CONFIGURED } from "@/lib/api";

function Inner() {
  const view = pmView(useSearchParams().get("view"));
  return (
    <MachinePage title="PM plan"
      description="Preventive maintenance for this machine: intervals tuned from real failures, tasks and PFMEA rows. Fixed rules recommend with the evidence; a person accepts. Read-only toward the CMMS."
      action={() => (!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : null)}>
      {({ machine, line }) => (
        <div className="space-y-5">
          <UsagePanel machine={machine} plantId={line.plant_id} />
          <PmLineView lineId={line.id} machineId={machine.id} view={view} />
        </div>
      )}
    </MachinePage>
  );
}

export default function MachinePmPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
