"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { EngineeringShell } from "@/features/library/engineering-shell";
import { DoeView } from "@/features/library/doe-views";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const p = useParams<{ id: string; fmeaId?: string; doeId?: string }>();
  return (
    <EngineeringShell lineId={p.id} title="DOE study" crumb={{ label: "DOE", href: `/lines/${encodeURIComponent(p.id)}/engineering/doe` }}
      description="Run in the randomised order, enter the results, then read the effects, interactions and the recommended setting.">
      {() => <DoeView id={p.doeId!} />}
    </EngineeringShell>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
