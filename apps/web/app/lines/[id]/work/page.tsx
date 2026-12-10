"use client";
/** Line › Work (brief 143): one list of stops, work orders and PMs due for this line. */
import { Suspense } from "react";
import { LineFrame } from "@/features/lines/line-frame";
import { WorkPage } from "@/features/lines/work-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function LineWorkPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineFrame>{(ctx) => <WorkPage {...ctx} />}</LineFrame></Suspense>;
}
