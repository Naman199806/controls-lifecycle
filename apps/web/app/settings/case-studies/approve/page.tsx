"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ApprovalView } from "@/features/case-studies/approval-view";

/** The plant contact's signed approval link: /settings/case-studies/approve?token=csa_... (no login; see the PR's
 *  integration notes for lib/auth/paths.ts). */
function FromQuery() {
  const q = useSearchParams();
  return <ApprovalView token={q.get("token") ?? ""} />;
}

export default function CaseStudyApprovalPage() {
  return (
    <Suspense fallback={null}>
      <FromQuery />
    </Suspense>
  );
}
