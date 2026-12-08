"use client";
/** Machine › Maintenance › Work orders (brief 104): this machine's work order and failure history (imported, read-only). */
import Link from "next/link";
import { Suspense } from "react";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { FailureHistory } from "@/features/work-orders/failure-history";

export default function MachineWorkOrdersPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={5} />}>
      <MachinePage title="Work orders" description="Work orders imported from your CMMS for this machine. Read-only: nothing is written back."
        action={() => <Link href="/work-orders" className="text-sm text-accent-strong hover:underline">Import work orders</Link>}>
        {({ machine }) => <FailureHistory machineId={machine.id} />}
      </MachinePage>
    </Suspense>
  );
}
