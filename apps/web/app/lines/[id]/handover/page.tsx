"use client";
/** Line › Handover (brief 289): the shift handover drafted from the line's data; /lines/{id}/handover?id= opens one. */
import { Suspense } from "react";
import { CatchUpNote } from "@/features/catch-up/catch-up-note";
import { ClockNote } from "@/features/source-clock/lazy";
import { PageSkeleton } from "@/components/ui/skeleton";
import { HandoverPage } from "@/features/handover/handover-page";
import { LineFrame } from "@/features/lines/line-frame";
import { FloorMode } from "@/features/floor-mode/floor-mode";

export default function LineHandoverRoute() {
  return (
    <FloorMode>
      <Suspense fallback={<PageSkeleton shape="detail" heading />}><LineFrame>{(ctx) => <><CatchUpNote lineId={ctx.line.id} /><ClockNote lineId={ctx.line.id} /><HandoverPage lineId={ctx.line.id} lineName={ctx.line.name} /></>}</LineFrame></Suspense>
    </FloorMode>
  );
}
