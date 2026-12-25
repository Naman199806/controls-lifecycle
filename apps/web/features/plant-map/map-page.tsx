"use client";
/** Plant › Map (brief 316): every line of the plant on the plant's floor plan, by state and OEE. */
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { DraftLines } from "@/features/draft-layout/plant-lines";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, EmptyState, PageHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { usePhone } from "../line-map/use-phone";
import { PlantTabs } from "../lines/plant-tabs";
import { POLL_MS } from "../live/logic";
import { usePoll } from "../live/use-poll";
import { SkeletonRows } from "../plants/skeleton-list";
import { useLoad } from "../plants/use-load";
import { getLineStates, getPlantMap } from "./api";
import { LineList, PlantFloor } from "./floor";
import { ImportPlan } from "./import-plan";

function Inner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const phone = usePhone();
  const [version, setVersion] = useState(0);
  const map = useLoad(() => getPlantMap(id), [id, version]);
  const live = usePoll(() => getLineStates(id), POLL_MS, [id]);

  if (map.error != null) return <ErrorNotice error={map.error} />;
  if (!map.data || map.data.plant_id !== id) return <SkeletonRows rows={6} label="Loading plant map" />;
  const data = map.data;
  const states = new Map((live.data ?? []).map((s) => [s.line_id, s]));
  const placed = data.lines.filter((l) => l.footprint);
  const unplaced = data.lines.filter((l) => !l.footprint);
  const drawn = data.plan && !phone;

  return (
    <div className="mx-auto max-w-7xl">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: data.plant_name, href: `/plants/${encodeURIComponent(id)}` }, { label: "Map" }]} />
      <PageHeader eyebrow={data.plant_name} title="Plant map"
        description="Every line on the plant's floor plan, with what it is doing now and its OEE. Choose a line to open its line map."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {(!API_CONFIGURED || data.lines.some((l) => l.sample)) && <Badge tone="info">Sample data</Badge>}
            {live.paused && <Badge tone="neutral">Paused while this tab is hidden</Badge>}
            {data.plants.length > 1 && (
              <>
                <label className="flex items-center gap-2 text-sm text-ink-muted">Plant
                  <select aria-label="Plant" className="min-h-11 rounded-md border border-line bg-surface px-2 text-sm text-ink md:min-h-0 md:py-1" value={id}
                    onChange={(e) => router.push(`/plants/${encodeURIComponent(e.target.value)}/map`)}>
                    {data.plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </label>
                <ButtonLink size="sm" href="/company/portfolio">Every plant at a glance</ButtonLink>
              </>
            )}
          </div>
        } />
      <PlantTabs plantId={id} />
      <div className="space-y-4">
        <DraftLines plantId={id} lines={data.lines} />
        {live.error != null && <ErrorNotice error={live.error} />}
        {data.lines.length === 0 ? (
          <EmptyState title="No lines in this plant" body="Add the plant's lines to see them here." />
        ) : (
          <>
            {!data.plan && (
              <Card className="px-4 py-3 text-sm text-ink-muted">
                No floor plan is saved for this plant yet, so its lines are shown as a list.
                {data.can_edit && <> Import the plant&apos;s CAD drawing below to place them.</>}
              </Card>
            )}
            {drawn ? (
              <>
                <PlantFloor key={`${id}:${data.plan!.updated_at}`} plan={data.plan!} lines={placed} states={states} />
                {unplaced.length > 0 && (
                  <section className="space-y-2">
                    <h2 className="text-sm font-semibold text-ink">Not on the plan</h2>
                    <LineList label="Lines not on the plan" lines={unplaced} states={states} />
                  </section>
                )}
              </>
            ) : <LineList label="Lines of this plant" lines={data.lines} states={states} />}
            <p className="text-xs text-ink-muted">
              {data.state_rule} OEE is the last finished week{data.week ? ` (${data.week})` : ""}. {data.oee_source}{" "}
              <Link className="underline" href={`/plants/${encodeURIComponent(id)}/overview`}>OEE and losses line by line</Link>
            </p>
          </>
        )}
        {data.can_edit && data.lines.length > 0 && <ImportPlan key={id} plantId={id} lines={data.lines} onSaved={() => setVersion((v) => v + 1)} />}
      </div>
    </div>
  );
}

export function PlantMapPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
