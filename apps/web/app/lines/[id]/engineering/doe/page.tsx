"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { EngineeringShell } from "@/features/library/engineering-shell";
import { DoeListView } from "@/features/library/doe-views";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const p = useParams<{ id: string; fmeaId?: string; doeId?: string }>();
  return (
    <EngineeringShell lineId={p.id} title="Design of experiments"
      description="Find the settings that matter with a planned set of runs instead of one change at a time. Designs and statistics are computed by fixed rules with their sources shown.">
      {(ctx) => <DoeListView ctx={ctx} />}
    </EngineeringShell>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
