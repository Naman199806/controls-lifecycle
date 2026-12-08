"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { LineComplianceShell } from "@/features/compliance/line-shell";
import { LotoLog } from "@/features/compliance/loto-view";

function LineLotoInner() {
  const { id } = useParams<{ id: string }>();
  const incident = useSearchParams()?.get("incident") ?? undefined;
  return (
    <LineComplianceShell lineId={id} section="loto"
      description="Digital lockout/tagout log for this line: energy sources per machine, who locked, the zero-energy check and the release.">
      {({ line, machines }) => <LotoLog lineId={line.id} machines={machines} incidentId={incident} />}
    </LineComplianceShell>
  );
}

export default function LineLotoPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineLotoInner /></Suspense>;
}
