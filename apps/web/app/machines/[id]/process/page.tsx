"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { ProcessView } from "@/features/process/process-view";

function ProcessPageInner() {
  const { id } = useParams<{ id: string }>();
  return <ProcessView machineId={id} />;
}

export default function MachineProcessPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><ProcessPageInner /></Suspense>;
}
