"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { TroubleshootView } from "@/features/troubleshoot/troubleshoot-view";

function TroubleshootPageInner() {
  const { id } = useParams<{ id: string }>();
  return <TroubleshootView machineId={id} />;
}

export default function MachineTroubleshootPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><TroubleshootPageInner /></Suspense>;
}
