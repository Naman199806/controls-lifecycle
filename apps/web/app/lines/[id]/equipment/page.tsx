"use client";
/** Line › Equipment (brief 143): the machine tree and the selected machine beside it. */
import { Suspense } from "react";
import { EquipmentPage } from "@/features/lines/equipment-view";
import { LineFrame } from "@/features/lines/line-frame";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function LineEquipmentPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineFrame>{(ctx) => <EquipmentPage {...ctx} />}</LineFrame></Suspense>;
}
