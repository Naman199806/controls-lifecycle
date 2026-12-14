import { Suspense } from "react";
import { MachineRecordPage } from "@/features/machine-record";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachineRecordRoute() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><MachineRecordPage /></Suspense>;
}
