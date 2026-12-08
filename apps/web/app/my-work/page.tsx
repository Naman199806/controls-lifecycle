"use client";
/** My work (brief 104): the maintenance technician's landing page. */
import { Suspense } from "react";
import { MyWorkView } from "@/features/personas/my-work-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MyWorkPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><MyWorkView /></Suspense>;
}
