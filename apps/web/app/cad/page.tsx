"use client";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { listParts } from "@/features/cad/api";
import { PartsList } from "@/features/cad/parts-list";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

export default function CadPartsPage() {
  const list = useLoad(() => listParts(), []);
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Fixtures and brackets"
        description="Simple parts from templates: sensor brackets, mounting plates, clamp blocks, guard panels, V-nests. The AI can fill the values; fixed manufacturability rules check them; a person approves. Drafts, never safety-rated."
        actions={<span className="flex items-center gap-3">
          {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
          <ButtonLink variant="primary" href="/cad/new">New part</ButtonLink>
        </span>} />
      {list.error != null ? <ErrorNotice error={list.error} />
        : !list.data ? <SkeletonRows rows={5} label="Loading parts" />
        : <PartsList items={list.data.items} />}
    </div>
  );
}
