"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { LineComplianceShell } from "@/features/compliance/line-shell";
import { LotoRecordView } from "@/features/compliance/loto-record";

function LotoRecordInner() {
  const { id, recordId } = useParams<{ id: string; recordId: string }>();
  return (
    <LineComplianceShell lineId={id} section="loto" crumb="Lockout record"
      description="One lockout: what was isolated, whose padlocks, the zero-energy check and the release. Print it for the board or the file.">
      {({ machines }) => (
        <LotoRecordView recordId={recordId} machineName={(mid) => machines.find((m) => m.id === mid)?.name ?? "Machine"} />
      )}
    </LineComplianceShell>
  );
}

export default function LotoRecordPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LotoRecordInner /></Suspense>;
}
