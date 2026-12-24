"use client";
/**
 * Line › Performance › PMs due (brief 104). The PM plan moved to each machine (Machine › Maintenance › PM plan);
 * the line keeps a roll-up linking down. Old links that named a machine (`?machine=`) redirect there.
 */
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { peek } from "@/features/add-files/handoff";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { LinePmRollup } from "@/features/lines/pm-rollup";
import { LineTabs } from "@/features/lines/line-tabs";
import { PmAuditPanel } from "@/features/pm-audit/pm-audit-panel";
import { getLine, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

function LinePmInner() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const machineParam = search.get("machine");
  useEffect(() => {
    if (!machineParam) return;
    const view = search.get("view");
    router.replace(`/machines/${encodeURIComponent(machineParam)}/pm${view ? `?view=${encodeURIComponent(view)}` : ""}`);
  }, [machineParam, search, router]);
  const ctx = useLoad(async () => {
    const [line, machines] = await Promise.all([getLine(id), listMachines(id)]);
    return { line, machines };
  }, [id]);

  // A PM task list from "Add your files": the import sits with a machine's PM tasks and reads rows for the whole line.
  const first = ctx.data?.machines[0]?.id;
  useEffect(() => {
    if (first && peek("pm_tasks")) router.replace(`/machines/${encodeURIComponent(first)}/pm?view=tasks`);
  }, [first, router]);

  if (machineParam) return <SkeletonRows rows={4} label="Opening the machine's PM plan" />;
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, machines } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader eyebrow={line.name} title="PMs due"
        description="What is due across the line's machines. Each machine keeps its own PM plan: open it to tune intervals, review tasks and PFMEA rows."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      {machines.length === 0 && peek("pm_tasks") && <p role="status" className="mb-3 text-sm text-ink">Your PM task list is waiting: add a machine to this line first, then drop the file again.</p>}
      <LinePmRollup lineId={line.id} machines={machines.map((m) => ({ id: m.id, name: m.name }))} />
      <section aria-labelledby="pm-audit" className="mt-8">
        <h2 id="pm-audit" className="text-sm font-semibold text-ink">PM audit</h2>
        <p className="mb-3 text-xs text-ink-muted">Every machine against four fixed rules: completion, failures despite PM, PMs that never find anything, and intervals longer than the manual.</p>
        <PmAuditPanel lineId={line.id} />
      </section>
    </div>
  );
}

export default function LinePmPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LinePmInner /></Suspense>;
}
