"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listProposals } from "@/features/proposals/api";
import { ProposalsView } from "@/features/proposals/proposals-view";
import type { Proposal } from "@/features/proposals/types";
import { API_CONFIGURED } from "@/lib/api";

function LineProposalsInner() {
  const { id } = useParams<{ id: string }>();
  const loss = useSearchParams().get("loss");
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const list = useLoad(() => listProposals(id), [id]);
  const [edits, setEdits] = useState<Record<string, Proposal>>({});   // changes made on this page since the load
  const items = list.data ? list.data.items.map((x) => edits[x.id] ?? x) : null;
  const itemsKey = items ? items.length : -1;

  useEffect(() => {   // deep links: /lines/{id}/proposals#{proposal id} (dashboard tile), ?loss=<reason> (KPIs)
    if (itemsKey < 0 || typeof window === "undefined") return;
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: "start" });
    else if (loss) document.querySelector("[data-focused]")?.scrollIntoView({ block: "start" });
  }, [itemsKey, loss]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const lineHref = `/lines/${encodeURIComponent(line.id)}`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: lineHref },
        { label: "Improvements" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Improvements`}
        description="What to fix or automate next, short and long term, with estimated cost and payback. AI proposes and cites; the money is a fixed calculation from inputs you can see and edit; a person decides."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      {list.error != null ? <ErrorNotice error={list.error} />
        : !items ? <SkeletonRows rows={6} label="Loading proposals" />
        : <ProposalsView lineId={id} items={items} plantId={plant.id} focusLoss={loss}
            onChange={(p) => setEdits((e) => ({ ...e, [p.id]: p }))}
            onGenerated={() => { setEdits({}); list.reload(); }} />}
    </div>
  );
}

export default function LineProposalsPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineProposalsInner /></Suspense>;
}
