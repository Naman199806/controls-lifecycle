"use client";
/** HMI setup for one machine. Integration notes ask for a link from the machine page (or a tab there). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PageHeader, Skeleton } from "@/components/ui/primitives";
import { HmiSetup } from "@/features/hmi/hmi-setup";

function Setup() {
  const { machineId } = useParams<{ machineId: string }>();
  return <HmiSetup machineId={machineId} />;
}

export default function Page() {
  return (
    <div className="mx-auto min-w-0 max-w-[1400px] space-y-4">
      <PageHeader eyebrow="Machine" title="Lineside HMI"
        description="Read alarms from the HMI and PLC, and put the answer back on the operator's screen. Read-only toward the machine." />
      <Suspense fallback={<Skeleton className="h-64" />}>
        <Setup />
      </Suspense>
    </div>
  );
}
