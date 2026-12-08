"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { FaultTraceView } from "@/features/fault-trace/fault-trace-view";

function FaultTracePageInner() {
  const { id } = useParams<{ id: string }>();
  const q = useSearchParams();
  return <FaultTraceView key={`${q.get("code")}|${q.get("tag")}`} machineId={id} initialCode={q.get("code")}
    initialTag={q.get("tag")} mock={q.get("mock")} />;
}

export default function MachineFaultTracePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><FaultTracePageInner /></Suspense>;
}
