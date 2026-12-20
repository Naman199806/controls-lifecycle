"use client";
/** Line › Handover (brief 289): the shift handover drafted from the line's data; /lines/{id}/handover?id= opens one. */
import { Suspense } from "react";
import { PageSkeleton } from "@/components/ui/skeleton";
import { HandoverPage } from "@/features/handover/handover-page";
import { LineFrame } from "@/features/lines/line-frame";

export default function LineHandoverRoute() {
  return <Suspense fallback={<PageSkeleton shape="detail" heading />}><LineFrame>{(ctx) => <HandoverPage lineId={ctx.line.id} lineName={ctx.line.name} />}</LineFrame></Suspense>;
}
