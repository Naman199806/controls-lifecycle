"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getSop } from "@/features/sops/api";
import { SopSkillsNav } from "@/features/sops/bits";
import { KIND_LABEL, sopHref, sopsHref } from "@/features/sops/logic";
import { SopPhone } from "@/features/sops/sop-phone";
import { SopView } from "@/features/sops/sop-view";
import type { Sop } from "@/features/sops/types";
import { API_CONFIGURED } from "@/lib/api";

function SopInner() {
  const { id, sopId } = useParams<{ id: string; sopId: string }>();
  const phone = useSearchParams().get("view") === "phone";
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const got = useLoad(() => getSop(sopId), [sopId]);
  const [edit, setEdit] = useState<Sop | null>(null);
  const sop = edit && edit.id === sopId ? edit : got.data;

  if (got.error != null) return <ErrorNotice error={got.error} />;
  if (!sop) return <SkeletonRows rows={6} label="Loading SOP" />;
  if (phone) return <div className="px-1 py-2"><SopPhone sop={sop} fullHref={sopHref(id, sop.id)} /></div>;
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "SOPs", href: sopsHref(line.id) },
        { label: sop.title },
      ]} />
      <PageHeader eyebrow={`${line.name} · ${KIND_LABEL[sop.kind]}`} title={sop.title}
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <SopSkillsNav lineId={line.id} />
      <SopView sop={sop} onChange={setEdit} plantId={plant.id} />
    </div>
  );
}

export default function SopPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><SopInner /></Suspense>;
}
