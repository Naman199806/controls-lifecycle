"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { EngineeringShell } from "@/features/library/engineering-shell";
import { FmeaListView } from "@/features/library/fmea-views";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const p = useParams<{ id: string; fmeaId?: string; doeId?: string }>();
  return (
    <EngineeringShell lineId={p.id} title="FMEAs"
      description="Process, design and equipment FMEAs for this line. Action priority follows the AIAG-VDA table and is computed by fixed rules; data-driven proposals from breakdowns appear as rows to accept.">
      {(ctx) => <FmeaListView ctx={ctx} />}
    </EngineeringShell>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
