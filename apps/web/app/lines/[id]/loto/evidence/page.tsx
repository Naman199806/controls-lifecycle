"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { EvidenceView } from "@/features/compliance/evidence-view";
import { LineComplianceShell } from "@/features/compliance/line-shell";

function LineEvidenceInner() {
  const { id } = useParams<{ id: string }>();
  return (
    <LineComplianceShell lineId={id} section="evidence"
      description="8D and 3D reports, SOP approvals, PFMEA versions and training sign-offs on this line, mapped to IATF 16949 and ISO 9001 clauses.">
      {({ line }) => <EvidenceView lineId={line.id} />}
    </LineComplianceShell>
  );
}

export default function LineEvidencePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineEvidenceInner /></Suspense>;
}
