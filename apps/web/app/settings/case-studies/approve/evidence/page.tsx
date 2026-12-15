"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { EvidenceApprovalView } from "@/features/case-studies/evidence/approve-view";

/** The plant's named approver (no login; /settings/case-studies/approve is a public prefix in lib/auth/paths.ts). */
function FromQuery() {
  return <EvidenceApprovalView id={useSearchParams().get("id") ?? ""} />;
}

export default function CaseStudyEvidenceApprovalPage() {
  return <Suspense fallback={null}><FromQuery /></Suspense>;
}
