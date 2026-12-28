"use client";
/** Line › Equipment › 3D view (brief 312): the published layout raised to its heights, with the 2D map's live states,
 *  constraint mark and machine card. A device that cannot draw it gets the 2D map (the list on a phone). */
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, PageHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { LineBody } from "../line-map/map-page";
import { OrderNote } from "../line-map/order-note";
import { sampleCount, useLineMap } from "../line-map/use-line-map";
import { LineTabs } from "../lines/line-tabs";
import { LineModels } from "../machine-models/line-list";
import { OverlayControls } from "../map-overlays/controls";
import { useMapOverlays } from "../map-overlays/use-overlays";
import { SkeletonRows } from "../plants/skeleton-list";
import { MotionPanel, ReplayStops } from "./motion-panel";
import { withSampleSurroundings } from "./sample-surroundings";
import { detectSupport, type Support } from "./support";
import { useMotion } from "./use-motion";
import { CloseUp } from "./close-up";
import { SavedViews } from "./saved-views";
import { lookOf } from "./surroundings";
import { Line3D, type ViewHandle } from "./view3d";

let detected: Support | undefined;
const never = () => () => {};
/** Asked once per page load, in the browser only (null while rendering on the server). */
const useSupport = () => useSyncExternalStore<Support | null>(never, () => (detected ??= detectSupport()), () => null);

function Inner() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const { ctx, mock, layout, live, order, error } = useLineMap(id, sampleCount(query.get("sample")));
  const overlays = useMapOverlays(id, live.data?.data.machines.map((m) => m.id) ?? [], mock);
  const support = useSupport();
  const view3d = useRef<ViewHandle>(null);
  const [anyway, setAnyway] = useState(false);
  const [failed, setFailed] = useState(false);
  const stored = layout.data?.layout ?? null;
  const published = useMemo(() => (stored && !API_CONFIGURED && query.get("surround") === "1" ? withSampleSurroundings(stored, !query.get("sample")) : stored), [stored, query]);
  const shownLive = overlays.frame && live.data ? { ...live.data.data, machines: overlays.frame.machines } : live.data?.data;
  const motion = useMotion({ lineId: id, layout: published, machines: shownLive?.machines, overlays, mockMachines: mock, weak: support === "weak" });

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const in3d = !failed && (support === "ok" || (support === "weak" && anyway));
  const shown = shownLive;
  const constraintId = overlays.frame ? overlays.frame.constraintId : live.data?.constraintId ?? null;
  return (
    <div className="mx-auto max-w-7xl">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "3D" },
      ]} />
      <PageHeader eyebrow={line.name} title="Line in 3D"
        description="The line's footprints raised to their height, with what each machine is doing now. Read-only: nothing is sent to the line."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            {overlays.frame && <Badge tone="info">Replay, not live</Badge>}
            {live.paused && <Badge tone="neutral">Paused while this tab is hidden</Badge>}
            <ButtonLink size="sm" href={`/plants/${encodeURIComponent(plant.id)}/map?view=3d`}>Whole plant</ButtonLink>
            <ButtonLink size="sm" href={`/floor?v=tv&l=${encodeURIComponent(line.id)}`}>Floor TV</ButtonLink>
            <ButtonLink size="sm" href={`/lines/${encodeURIComponent(line.id)}/map`}>2D map</ButtonLink>
          </div>
        } />
      <LineTabs lineId={line.id} />
      {error != null && <div className="mb-4"><ErrorNotice error={error} /></div>}
      {/* In 3D the drawing comes first; the replay and belt panels are under it (brief 342). */}
      {!overlays.frame && <OrderNote order={order} machines={live.data?.data.machines ?? []} />}
      {!in3d && <OverlayControls o={overlays} />}
      {published && support && !in3d && (
        <Card className="mb-3 flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm text-ink" data-no-3d>
          <p>
            {support === "none" ? "This device cannot draw 3D (no WebGL), so this is the 2D view."
              : failed ? "The 3D view stopped on this device, so this is the 2D view."
                : "This device is likely to be slow in 3D, so this is the 2D view."}
          </p>
          {support === "weak" && !anyway && !failed && <Button size="sm" onClick={() => setAnyway(true)}>Show 3D anyway</Button>}
        </Card>
      )}
      {live.data && shown && layout.data && support
        ? <LineBody layout={published} kiosk={false} startedAt={layout.data.at} marks={overlays.marks} at={overlays.frame ? overlays.t : undefined}
            live={shown}
            constraintId={constraintId}
            drawing={in3d && published
              ? (props) => {
                const chosen = props.selected ? shown.machines.find((m) => m.id === props.selected) : undefined;
                return (
                  <>
                    <Line3D {...props} lineId={line.id} layout={published} machines={shown.machines} constraintId={constraintId} marks={overlays.marks} moving={motion.moving} light={support === "weak"} startedAt={layout.data!.at} onFail={() => setFailed(true)}
                      ref={view3d} tools={<SavedViews lineId={line.id} handle={view3d} />} />
                    {chosen && <CloseUp machineId={chosen.id} name={chosen.name} layout={published} live={chosen} light={support === "weak"} look={lookOf(query.get("look"), null, false)} />}
                    <div className="mt-3">
                      <OverlayControls o={overlays} />
                      <ReplayStops o={overlays} />
                      <MotionPanel motion={motion} />
                    </div>
                  </>
                );
              }
              : undefined} />
        : error == null ? <SkeletonRows rows={6} label="Loading line in 3D" /> : null}
      {live.data && <LineModels machines={live.data.data.machines} />}
    </div>
  );
}

export function Line3DPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
