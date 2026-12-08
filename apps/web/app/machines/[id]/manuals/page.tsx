"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { ManualsView } from "@/features/manuals/manuals-view";

function ManualsPageInner() {
  const { id } = useParams<{ id: string }>();
  return <ManualsView machineId={id} />;
}

export default function MachineManualsPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><ManualsPageInner /></Suspense>;
}
