"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { StatusView } from "@/features/ops-status/status-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const { tenant } = useParams<{ tenant: string }>();
  return <StatusView tenantId={tenant} />;
}

export default function PlantStatusPage() {
  return <Suspense fallback={<SkeletonRows rows={2} />}><Inner /></Suspense>;
}
