"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PrepView } from "@/features/my-team/prep-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** /team/<person>: 1:1 prep (brief 226). The id is request data, so it is read inside Suspense. */
function Prep() {
  const { personId } = useParams<{ personId: string }>();
  return <PrepView key={personId} personId={personId} />;
}

export default function PrepPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Prep /></Suspense>;
}
