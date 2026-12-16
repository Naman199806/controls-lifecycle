"use client";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { periodOptions } from "@/features/contribution/logic";
import { OnePagerView } from "@/features/contribution/one-pager-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** /people/<person>/one-pager (brief 229). */
function OnePager() {
  const { id } = useParams<{ id: string }>();
  const period = useSearchParams().get("period") ?? periodOptions(new Date())[0].key;
  const router = useRouter();
  return <OnePagerView key={id} personId={decodeURIComponent(id)} period={period} onPeriod={(p) => router.replace(`/people/${id}/one-pager?period=${p}`)} />;
}

export default function OnePagerPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><OnePager /></Suspense>;
}
