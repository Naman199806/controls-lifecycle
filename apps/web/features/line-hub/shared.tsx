"use client";
/** Line Hub (brief 121) shared pieces: the line page frame, the mock-only "view as" picker, and the
 *  status badges. (DiffView lives in components/ui/diff-view.tsx since brief 132.) */
import { useParams } from "next/navigation";
import { useSyncExternalStore, type ReactNode } from "react";
import { Breadcrumbs, type Crumb } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, Select } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { CR_STATUS_LABEL, CR_TONE, STATUS_LABEL } from "./logic";
import { PEOPLE, mockViewer, setMockViewer, subscribeViewer } from "./mock";
import type { CrStatus, ItemStatus } from "./types";

const enc = encodeURIComponent;

/** The name a change is signed with: the sample person in mock mode; typed by the person otherwise. */
export function myName(): string {
  return API_CONFIGURED ? "" : PEOPLE.find((p) => p.user_id === mockViewer())?.name ?? "";
}

/** Sample data only: pick which of the four sample people this browser plays. */
export function ViewAs({ onChange }: { onChange?: () => void }) {
  const v = useSyncExternalStore(subscribeViewer, mockViewer, () => "u-erin");
  if (API_CONFIGURED) return null;
  return (
    <label className="flex items-center gap-2 text-xs text-ink-muted">
      <Badge tone="info">Sample data</Badge>
      <span className="whitespace-nowrap">View as</span>
      <Select aria-label="View as" value={v} className="w-auto"
        onChange={(e) => { setMockViewer(e.target.value); onChange?.(); }}>
        {PEOPLE.map((p) => <option key={p.user_id} value={p.user_id}>{p.name} ({p.role})</option>)}
      </Select>
    </label>
  );
}

/** Frame for a page under /lines/[id]/hub: breadcrumbs, header and the line's tabs. */
export function LineHubFrame({ title, description, crumbs = [], actions, children, onViewer }: {
  title: string; description?: string; crumbs?: Crumb[]; actions?: ReactNode; children: (lineId: string) => ReactNode;
  onViewer?: () => void;
}) {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const hub = `/lines/${enc(line.id)}/hub`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        ...(crumbs.length ? [{ label: "Line main", href: hub }, ...crumbs] : [{ label: "Line main" }]),
      ]} />
      <PageHeader eyebrow={line.name} title={title} description={description}
        actions={<div className="flex flex-wrap items-center gap-2">{actions}<ViewAs onChange={onViewer} /></div>} />
      <LineTabs lineId={line.id} />
      {children(line.id)}
    </div>
  );
}

export function ItemStatusBadge({ status }: { status: ItemStatus }) {
  const tone = status === "published" ? "success" : status === "in_review" ? "info" : "neutral";
  return <Badge tone={tone}>{STATUS_LABEL[status]}</Badge>;
}

export function CrStatusBadge({ status }: { status: CrStatus }) {
  return <Badge tone={CR_TONE[status]}>{CR_STATUS_LABEL[status]}</Badge>;
}

export function Body({ text }: { text: string | null }) {
  if (!text) return <p className="text-sm text-ink-muted">This item is a file.</p>;
  return <div className="whitespace-pre-wrap text-[15px] leading-7 text-ink">{text}</div>;
}
