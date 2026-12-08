"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { LinePicker, useLineContext } from "@/features/sourcing/line-picker";
import { LineSourcingPanel, PlantRollup } from "@/features/sourcing/line-sourcing";
import { NO_ORDERS, getQuotesHref, sourcingHref } from "@/features/sourcing/logic";
import { API_CONFIGURED } from "@/lib/api";

function SourcingInner() {
  const params = useSearchParams();
  const router = useRouter();
  const lineId = params.get("line");
  const ctx = useLineContext(lineId);
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Sourcing"
        description="Request quotes from your distributors, refurbishers and surplus dealers, compare them with fixed rules, and record who chose what and why."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <ButtonLink href="/sourcing/suppliers">Suppliers</ButtonLink>
            <ButtonLink variant="primary" href={getQuotesHref({ catalog: "", line: lineId })}>New request for quote</ButtonLink>
          </div>
        } />
      <p className="mb-4 rounded-md border border-line bg-surface-sunken px-3 py-2 text-xs text-ink-muted">{NO_ORDERS}</p>
      <div className="mb-4">
        <LinePicker plants={ctx.plants} plantId={ctx.plantId} lines={ctx.lines} lineId={lineId}
          onPlant={(id) => { ctx.setPlantId(id); router.replace(sourcingHref(null)); }}
          onLine={(id) => router.replace(sourcingHref(id))} />
      </div>
      {ctx.error != null ? <ErrorNotice error={ctx.error} />
        : lineId ? <LineSourcingPanel lineId={lineId} />
          : ctx.plantId ? <PlantRollup plantId={ctx.plantId} /> : <SkeletonRows rows={3} label="Loading plants" />}
    </div>
  );
}

export default function SourcingPage() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><SourcingInner /></Suspense>;
}
