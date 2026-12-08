"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { ChangesView } from "@/features/plc-changes/changes-view";

function ChangesPageInner() {
  const { id } = useParams<{ id: string }>();
  const q = useSearchParams();
  return <ChangesView key={q.get("change") ?? ""} machineId={id} changeId={q.get("change")} mock={q.get("mock")} />;
}

export default function MachineChangesPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><ChangesPageInner /></Suspense>;
}
