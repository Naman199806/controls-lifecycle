"use client";
/** My work (brief 104): the maintenance technician's landing page. Brief 179 puts the orders assigned to me on top. */
import { Suspense } from "react";
import { MyWorkView } from "@/features/personas/my-work-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MyOrders } from "@/features/work-orders/my-orders";
import { FloorMode } from "@/features/floor-mode/floor-mode";

export default function MyWorkPage() {
  return (
    <FloorMode>
      <div className="space-y-4">
        <MyOrders />
        <Suspense fallback={<SkeletonRows rows={6} />}><MyWorkView /></Suspense>
      </div>
    </FloorMode>
  );
}
