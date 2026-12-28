"use client";
/** Line › Overview (brief 143): the answer first. See features/lines/line-overview.tsx. */
import { Suspense } from "react";
import { CatchUpNote } from "@/features/catch-up/catch-up-note";
import { ClockNote } from "@/features/source-clock/lazy";
import { LineFrame } from "@/features/lines/line-frame";
import { LineOverviewPage } from "@/features/lines/line-overview";
import { PageSkeleton } from "@/components/ui/skeleton";

export default function LinePage() {
  return <Suspense fallback={<PageSkeleton shape="detail" heading />}><LineFrame>{(ctx) => <><CatchUpNote lineId={ctx.line.id} /><ClockNote lineId={ctx.line.id} /><LineOverviewPage {...ctx} /></>}</LineFrame></Suspense>;
}
