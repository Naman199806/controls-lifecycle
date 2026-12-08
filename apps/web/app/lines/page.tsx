"use client";
/** Lines (brief 104 addendum): the line picker. Every persona starts by choosing a line. */
import { Suspense } from "react";
import { LinePicker } from "@/features/personas/line-picker";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function LinesPage() {
  return <Suspense fallback={<SkeletonRows rows={4} label="Loading lines" />}><LinePicker /></Suspense>;
}
