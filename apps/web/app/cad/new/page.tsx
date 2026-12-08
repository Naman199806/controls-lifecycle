"use client";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { listTemplates } from "@/features/cad/api";
import { PartEditor } from "@/features/cad/part-editor";
import type { TemplateKey } from "@/features/cad/types";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

/** /cad/new?template=sensor_bracket&proposal=<id>&proposal_title=...&request=... (links from proposal cards). */
function NewPartInner() {
  const q = useSearchParams();
  const templates = useLoad(() => listTemplates(), []);
  const proposalTitle = q.get("proposal_title");
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Fixtures and brackets", href: "/cad" }, { label: "New part" }]} />
      <PageHeader title="New part"
        description={proposalTitle ? `A part for the improvement proposal “${proposalTitle}”.`
          : "Pick a template, fill in the values (or let the AI propose them), check, build and approve."} />
      {templates.error != null ? <ErrorNotice error={templates.error} />
        : !templates.data ? <SkeletonRows rows={8} label="Loading templates" />
        : <PartEditor templates={templates.data} start={{
            template: q.get("template") as TemplateKey | null, proposalId: q.get("proposal"), proposalTitle,
            request: q.get("request") ?? "" }} />}
    </div>
  );
}

export default function NewPartPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><NewPartInner /></Suspense>;
}
