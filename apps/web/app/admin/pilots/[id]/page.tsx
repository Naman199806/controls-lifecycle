"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PilotWeekPage } from "@/features/pilot-week/pilot-week-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <PilotWeekPage planId={id} />;
}

export default function PilotWeekAdminPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
