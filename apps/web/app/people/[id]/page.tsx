"use client";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { periodOptions } from "@/features/contribution/logic";
import { RecordView } from "@/features/contribution/record-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** /people/<person>: the contribution record (brief 229). Request data is read inside Suspense. */
function Record() {
  const { id } = useParams<{ id: string }>();
  const period = useSearchParams().get("period") ?? periodOptions(new Date())[0].key;
  const router = useRouter();
  return <RecordView key={id} personId={decodeURIComponent(id)} period={period} onPeriod={(p) => router.replace(`/people/${id}?period=${p}`)} />;
}

export default function PersonPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Record /></Suspense>;
}
