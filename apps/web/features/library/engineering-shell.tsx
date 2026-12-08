"use client";
/** Line › Engineering frame (brief 106): breadcrumbs, header, the line hub tabs and the engineering pages as pills
 *  (Library · FMEAs · DOE · Designs & fixtures) plus links to SOPs, Skills and Safety (no rebuild). */
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, cx, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

export interface LineCtx { line: { id: string; name: string; plant_id: string }; plant: { id: string; name: string }; machines: { id: string; name: string }[] }

const PILL = "inline-flex h-10 shrink-0 items-center whitespace-nowrap rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-8";

export function engineeringPages(lineId: string) {
  const base = `/lines/${encodeURIComponent(lineId)}/engineering`;
  return [
    { key: "library", label: "Library", href: base },
    { key: "fmea", label: "FMEAs", href: `${base}/fmea` },
    { key: "doe", label: "DOE", href: `${base}/doe` },
    { key: "designs", label: "Designs & fixtures", href: `${base}/designs` },
  ];
}

export function EngineeringShell({ lineId, title, description, crumb, actions, children }: {
  lineId: string; title: string; description: string; crumb?: { label: string; href?: string };
  actions?: (ctx: LineCtx) => ReactNode; children: (ctx: LineCtx) => ReactNode;
}) {
  const path = usePathname() ?? "";
  const ctx = useLoad(async () => {
    const line = await getLine(lineId);
    const [plant, machines] = await Promise.all([getPlant(line.plant_id), listMachines(lineId)]);
    return { line, plant, machines: machines.map((m) => ({ id: m.id, name: m.name })) } as LineCtx;
  }, [lineId]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const pages = engineeringPages(line.id);
  const active = [...pages].reverse().find((p) => path === p.href || path.startsWith(`${p.href}/`))?.key ?? "library";
  const enc = encodeURIComponent;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: "Engineering", href: crumb ? `/lines/${enc(line.id)}/engineering` : undefined },
        ...(crumb ? [crumb] : []),
      ]} />
      <PageHeader eyebrow={`${line.name} · Engineering`} title={title} description={description}
        actions={<>{!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}{actions?.(ctx.data)}</>} />
      <LineTabs lineId={line.id} />
      <nav aria-label="Engineering pages" className="-mt-2 mb-5 flex gap-2 overflow-x-auto pb-0.5">
        {pages.map((p) => (
          <Link key={p.key} href={p.href} aria-current={p.key === active ? "page" : undefined}
            className={cx(PILL, p.key === active ? "border-accent bg-accent-soft text-accent-strong" : "border-line bg-surface text-ink-muted hover:text-ink")}>
            {p.label}
          </Link>
        ))}
        <span aria-hidden className="mx-1 self-center text-ink-faint">|</span>
        {[["SOPs", "sops"], ["Skills", "skills"], ["Safety", "loto"]].map(([label, seg]) => (
          <Link key={seg} href={`/lines/${enc(line.id)}/${seg}`} className={cx(PILL, "border-dashed border-line text-ink-muted hover:text-ink")}>
            {label} ↗
          </Link>
        ))}
      </nav>
      {children(ctx.data)}
    </div>
  );
}
