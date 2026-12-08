"use client";
/** Machine › Maintenance › LOTO (brief 104): lockout/tagout records for this machine. The line keeps the overview. */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { LotoLog } from "@/features/compliance/loto-view";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const incident = useSearchParams()?.get("incident") ?? undefined;
  return (
    <MachinePage title="LOTO" description="Lockout/tagout on this machine: energy sources, who locked, the zero-energy check and the release.">
      {({ machine, line }) => <LotoLog lineId={line.id} machines={[machine]} machineId={machine.id} incidentId={incident} />}
    </MachinePage>
  );
}

export default function MachineLotoPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
