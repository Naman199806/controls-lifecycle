"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { AuditTrail } from "@/features/compliance/audit-view";
import { LineComplianceShell } from "@/features/compliance/line-shell";

function LineAuditInner() {
  const { id } = useParams<{ id: string }>();
  return (
    <LineComplianceShell lineId={id} section="audit"
      description="Everything people did on this line: confirmations, approvals, incident events and lockouts. Append-only.">
      {({ line }) => <AuditTrail lineId={line.id} title={`Audit trail · ${line.name}`} />}
    </LineComplianceShell>
  );
}

export default function LineAuditPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineAuditInner /></Suspense>;
}
