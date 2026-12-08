"use client";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getPart, listTemplates } from "@/features/cad/api";
import { partStatus } from "@/features/cad/logic";
import { PartEditor } from "@/features/cad/part-editor";
import type { CadPart } from "@/features/cad/types";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function PartInner() {
  const { id } = useParams<{ id: string }>();
  const data = useLoad(async () => {
    const [templates, part] = await Promise.all([listTemplates(), getPart(id)]);
    return { templates, part };
  }, [id]);
  const [latest, setLatest] = useState<CadPart | null>(null);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={8} label="Loading part" />;
  const part = latest && latest.id === id ? latest : data.data.part;
  const s = partStatus(part);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Fixtures and brackets", href: "/cad" }, { label: part.title }]} />
      <PageHeader eyebrow={part.template_label} title={part.title}
        description={part.origin === "ai" ? `${part.label}. Values marked AI carry the reason the AI gave.` : part.label}
        actions={<span className="flex flex-wrap items-center gap-2">
          <Badge tone={s.tone}>{s.label}</Badge>
          {part.is_guard && <Badge tone="info">Guard: needs a qualified person&apos;s assessment</Badge>}
        </span>} />
      <PartEditor key={data.data.part.id} templates={data.data.templates} part={data.data.part} onSaved={setLatest} />
    </div>
  );
}

export default function CadPartPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><PartInner /></Suspense>;
}
