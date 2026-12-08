"use client";
/** Frame for the line's safety and quality pages (/lines/{id}/loto, /evidence, /audit): breadcrumbs, line tabs and
 *  the section's own tabs. Line-first: everything here is one line's data. */
import Link from "next/link";
import type { ReactNode } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, cx } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import type { Line, Machine, Plant } from "@/lib/types";

export type ComplianceSection = "loto" | "evidence" | "audit";

const enc = encodeURIComponent;

export function complianceTabs(lineId: string): { key: ComplianceSection; label: string; href: string }[] {
  const base = `/lines/${enc(lineId)}/loto`;
  return [
    { key: "loto", label: "Lockouts (LOTO)", href: base },
    { key: "evidence", label: "Quality evidence", href: `${base}/evidence` },
    { key: "audit", label: "Audit trail", href: `${base}/audit` },
  ];
}

export interface LineContext { line: Line; plant: Plant; machines: Machine[] }

export function LineComplianceShell({ lineId, section, crumb, description, actions, children }: {
  lineId: string; section: ComplianceSection; crumb?: string; description: string; actions?: ReactNode;
  children: (ctx: LineContext) => ReactNode;
}) {
  const ctx = useLoad(async () => {
    const line = await getLine(lineId);
    const [plant, machines] = await Promise.all([getPlant(line.plant_id), listMachines(line.id)]);
    return { line, plant, machines };
  }, [lineId]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const tabs = complianceTabs(line.id);
  const label = tabs.find((t) => t.key === section)!.label;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="print:hidden">
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" },
          { label: plant.name, href: `/plants/${enc(plant.id)}` },
          { label: line.name, href: `/lines/${enc(line.id)}` },
          ...(crumb ? [{ label, href: tabs.find((t) => t.key === section)!.href }, { label: crumb }] : [{ label }]),
        ]} />
      </div>
      <PageHeader eyebrow={plant.name} title={`${line.name} · Safety and quality`} description={description}
        actions={<div className="flex items-center gap-2 print:hidden">{!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}{actions}</div>} />
      <div className="print:hidden">
        <LineTabs lineId={line.id} />
        <nav aria-label="Safety and quality" className="-mt-2 mb-5 flex gap-2 overflow-x-auto">
          {tabs.map((t) => (
            <Link key={t.key} href={t.href} aria-current={t.key === section ? "page" : undefined}
              className={cx("inline-flex h-10 shrink-0 items-center rounded-md border px-3 text-sm md:h-8",
                t.key === section ? "border-accent bg-accent-soft font-medium text-ink" : "border-line text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
              {t.label}
            </Link>
          ))}
        </nav>
      </div>
      {children(ctx.data)}
    </div>
  );
}
