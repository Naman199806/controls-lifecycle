"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { EngineeringShell } from "@/features/library/engineering-shell";
import { FmeaEditor } from "@/features/library/fmea-views";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const p = useParams<{ id: string; fmeaId?: string; doeId?: string }>();
  return (
    <EngineeringShell lineId={p.id} title="FMEA" crumb={{ label: "FMEAs", href: `/lines/${encodeURIComponent(p.id)}/engineering/fmea` }}
      description="Edit in the table, save to score. A revision is released by a named approver once the completeness checks pass.">
      {() => <FmeaEditor id={p.fmeaId!} />}
    </EngineeringShell>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
