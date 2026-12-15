"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { EvidenceExportView } from "@/features/case-studies/evidence/export-view";

function FromQuery() {
  return <EvidenceExportView id={useSearchParams().get("id") ?? ""} />;
}

export default function CaseStudyExportPage() {
  return <Suspense fallback={null}><FromQuery /></Suspense>;
}
