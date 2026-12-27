"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getLineModel, listRuns } from "@/features/line-sim/api";
import { SimulateView } from "@/features/line-sim/simulate-view";
import { TryPanel } from "@/features/line-sim/try-panel";
import { useT } from "@/lib/i18n/use-locale";
import { listProposals } from "@/features/proposals/api";
import { API_CONFIGURED } from "@/lib/api";

/** /lines/{id}/simulate[?proposal={proposal id}]: simulate improvement proposals on this line's own model. */
function LineSimulateInner() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const proposal = query.get("proposal");
  const machine = query.get("machine");
  const reason = query.get("reason");
  const { t } = useT();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const data = useLoad(async () => {
    const [model, runs, props] = await Promise.all([
      getLineModel(id), listRuns(id),
      listProposals(id).catch(() => ({ items: [] as Awaited<ReturnType<typeof listProposals>>["items"] })),
    ]);
    const options = props.items.filter((p) => p.status === "draft" || p.status === "accepted")
      .map((p) => ({ id: p.id, title: p.title, machine: p.loss.machine_name }));
    return { model, runs: runs.items, options };
  }, [id]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Simulate" },
      ]} />
      <PageHeader eyebrow={line.name} title="Simulate"
        description="Try an improvement on a model of this line before spending money: OEE, output and the bottleneck, before and after, with ranges. A seeded, versioned calculation from the line's own data; no AI in the numbers."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      {data.error != null ? <ErrorNotice error={data.error} />
        : !data.data ? <SkeletonRows rows={8} label="Loading the line model" />
        : <div className="space-y-4">
            <TryPanel key={`${machine}|${reason}`} lineId={id} model={data.data.model.model} initialMachine={machine} initialReason={reason} />
            <details open={!machine} className="space-y-4">
              <summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold text-ink">{t("try_change.full")}</summary>
              <SimulateView lineId={id} initial={data.data.model} runs={data.data.runs} proposals={data.data.options}
                initialProposal={proposal} />
            </details>
          </div>}
    </div>
  );
}

export default function LineSimulatePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineSimulateInner /></Suspense>;
}
