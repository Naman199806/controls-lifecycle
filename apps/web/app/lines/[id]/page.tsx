"use client";
/** Line › Overview (brief 143): the answer first. See features/lines/line-overview.tsx. */
import { Suspense } from "react";
import { LineFrame } from "@/features/lines/line-frame";
import { LineOverviewPage } from "@/features/lines/line-overview";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function LinePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineFrame>{(ctx) => <LineOverviewPage {...ctx} />}</LineFrame></Suspense>;
}
