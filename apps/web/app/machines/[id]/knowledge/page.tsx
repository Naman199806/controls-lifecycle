"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { KnowledgeView } from "@/features/library/knowledge-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <KnowledgeView machineId={id} />;
}

export default function MachineKnowledgePage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
