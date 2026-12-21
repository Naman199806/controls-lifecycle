"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PilotCommandView } from "@/features/pilot-command/page-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <PilotCommandView planId={id} />;
}

export default function PilotCommandPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
