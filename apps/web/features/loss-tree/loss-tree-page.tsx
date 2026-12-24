"use client";
/** The plant's loss tree and fault-code map (brief 213). Tabs: Loss tree, Fault map, Changes. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState, PageHeader } from "@/components/ui/primitives";
import { getPlant, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loss, LOSS_USE_API } from "./api";
import { NameBar } from "./bits";
import { ChangesView } from "./changes-view";
import { FaultMapView } from "./fault-map-view";
import { TreeEditor } from "./tree-editor";
import { Needs } from "@/features/write-access/needs";

type Tab = "tree" | "faults" | "changes";
const TABS: { key: Tab; label: string }[] = [{ key: "tree", label: "Loss tree" }, { key: "faults", label: "Fault map" }, { key: "changes", label: "Changes" }];
const enc = encodeURIComponent;

export function LossTreePage() {
  const params = useSearchParams();
  const wanted = params.get("plant");
  const tab = (TABS.find((t) => t.key === params.get("tab"))?.key ?? "tree") as Tab;
  const ctx = useLoad(async () => {
    const plant = wanted ? await getPlant(wanted) : (await listPlants())[0];
    return { plant: plant ?? null, overview: plant ? await loss.overview(plant.id) : null };
  }, [wanted]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading the loss tree" />;
  const { plant, overview } = ctx.data;
  if (!plant || !overview) return <EmptyState title="No plant yet" body="Add a plant first, then it can have a loss tree." />;
  return (
    <div className="mx-auto max-w-[1100px]" data-testid="loss-tree-page">
      <Breadcrumbs items={[{ label: "Settings", href: "/settings/team" }, { label: "Loss tree" }]} />
      <PageHeader eyebrow={plant.name} title="Loss tree and fault map"
        description="The plant's own reasons for lost time, each rolled up to one of the six big losses so KPIs compare. A PLC fault code maps to a reason so most stops get a suggested reason without typing."
        actions={!LOSS_USE_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      <div className="mb-3"><NameBar /></div>
      <nav aria-label="Loss tree sections" className="mb-4 flex gap-1 border-b border-line">
        {TABS.map((t) => (
          <Link key={t.key} href={`/settings/loss-tree?plant=${enc(plant.id)}&tab=${t.key}`} aria-current={tab === t.key ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === t.key ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink"}`}>
            {t.label}{t.key === "changes" && overview.open_changes > 0 && <span className="ml-1.5 rounded-full bg-accent px-1.5 text-xs text-accent-ink" data-testid="open-changes">{overview.open_changes}</span>}
          </Link>))}
      </nav>
      {(tab === "tree" || tab === "faults") && (
        <Needs action={overview.tree.live ? null : "plant_settings.edit"} block>
          {tab === "tree" ? <TreeEditor plantId={plant.id} overview={overview} reload={ctx.reload} />
            : <FaultMapView plantId={plant.id} overview={overview} reload={ctx.reload} />}
        </Needs>
      )}
      {tab === "changes" && <ChangesView plantId={plant.id} overview={overview} reload={ctx.reload} />}
    </div>
  );
}
