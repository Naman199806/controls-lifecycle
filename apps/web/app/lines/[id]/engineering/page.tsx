"use client";
/**
 * Line › Engineering › Library: PLACEHOLDER from brief 104 (tab and route only). Brief 106 replaces this page with
 * the line's engineering library: documents with revisions, FMEAs, DOE studies, designs and fixtures.
 */
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { EmptyState, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function Inner() {
  const { id } = useParams<{ id: string }>();
  const line = useLoad(() => getLine(id), [id]);
  if (line.error != null) return <ErrorNotice error={line.error} />;
  if (!line.data) return <SkeletonRows rows={4} label="Loading line" />;
  const enc = encodeURIComponent(line.data.id);
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader eyebrow={line.data.name} title="Engineering library"
        description="Everything engineering for this line in one place: documents and revisions, FMEAs, DOE studies, designs and fixtures." />
      <LineTabs lineId={line.data.id} />
      <EmptyState title="The engineering library is coming"
        body="Upload, revise and export the line's FMEAs, DOE studies, designs and fixtures here soon. SOPs, skills and safety are already in this section."
        action={<Link className="text-sm text-accent-strong hover:underline" href={`/lines/${enc}/sops`}>Open SOPs</Link>} />
    </div>
  );
}

export default function LineEngineeringPage() {
  return <Suspense fallback={<SkeletonRows rows={4} />}><Inner /></Suspense>;
}
