"use client";
/** Line › Equipment › Map (brief 310). With ?kiosk=1 it is a floor TV (brief 294): no navigation, no links, the last
 *  data kept on the screen and marked stale when the network drops, and it reconnects by itself. */
import { BarePage } from "@/components/shell/bare-page";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, EmptyState, PageHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { DraftNotice } from "../draft-layout/notice";
import { FloorPlanSwitch } from "../layout-import/switch";
import { useFloorPlan } from "../layout-import/use-floor-plan";
import { LineTabs } from "../lines/line-tabs";
import type { LineLive } from "../live/types";
import { kioskLevel, staleWords } from "../offline/kiosk";
import { useSnapshot } from "../offline/use-snapshot";
import { OverlayControls } from "../map-overlays/controls";
import type { Marks } from "../map-overlays/types";
import { useMapOverlays } from "../map-overlays/use-overlays";
import { SkeletonRows } from "../plants/skeleton-list";
import { bufferFill, machineItems } from "./geometry";
import { LineMap } from "./line-map";
import { LineView, type PictureProps } from "./line-view";
import { useOnIt } from "./use-on-it";
import { MapList } from "./map-list";
import { CONSTRAINT_RULE, CONSTRAINT_SOURCE } from "./state";
import type { Layout } from "./types";
import { OrderNote } from "./order-note";
import { sampleCount, useLineMap } from "./use-line-map";
import { usePhone } from "./use-phone";

function Legend() {
  return <p className="mt-3 text-xs text-ink-muted">{CONSTRAINT_RULE} {CONSTRAINT_SOURCE}. Buffers are filled only from a mapped buffer level.</p>;
}

/** The line with its drawing (2D unless `drawing` is given), strip and list (brief 340), and the rule. A phone gets no
 *  2D drawing, only the strip and the list. */
export function LineBody({ layout, live, constraintId, kiosk, startedAt, drawing, marks: overlayMarks, at, id }: {
  id?: string;
  layout: Layout | null; live: LineLive; constraintId: string | null; kiosk: boolean; startedAt?: number;
  drawing?: (props: PictureProps) => ReactNode; marks?: Marks; at?: number;
}) {
  const phone = usePhone() && !kiosk;
  // The floor TV (/floor, brief 342) has no line in its address, so it names it.
  const param = useParams<{ id: string }>().id;
  const lineId = id ?? param;
  const marks = useOnIt(lineId, overlayMarks);
  const plan = useFloorPlan(lineId, drawing ? null : layout?.background);
  const byId = new Map(live.machines.map((m) => [m.id, m]));
  const onDrawing = layout ? machineItems(layout) : [];
  const drawnIds = new Set(onDrawing.map((i) => i.machine_id!));
  const rows = [
    ...onDrawing.map((i) => {
      const link = layout!.links.find((l) => l.from_item === i.id && l.kind === "product");
      const to = link && layout!.items.find((x) => x.id === link.to_item)?.machine_id;
      return {
        id: i.machine_id!, name: i.machine_name ?? i.label, live: byId.get(i.machine_id!),
        buffer: link ? bufferFill(link.buffer_units, byId.get(i.machine_id!), to ? byId.get(to) : undefined)?.text : null,
      };
    }),
    ...live.machines.filter((m) => !drawnIds.has(m.id)).map((m) => ({ id: m.id, name: m.name, live: m, buffer: null })),
  ];
  const undrawn = rows.slice(onDrawing.length);

  if (rows.length === 0) return <EmptyState title="No machines on this line" body="Add the line's machines to see them here." />;
  const flat = !drawing && layout && !phone;
  const picture = layout && (drawing || !phone)
    ? (props: PictureProps) => (
      <>
        {!drawing && !kiosk && <div className="mb-2"><FloorPlanSwitch plan={plan} /></div>}
        {drawing?.(props) ?? (flat && <LineMap {...props} layout={layout} machines={live.machines} constraintId={constraintId} kiosk={kiosk} startedAt={startedAt} marks={marks} underlay={plan.underlay} />)}
        {undrawn.length > 0 && (
          <div className="mt-3">
            <h2 className="mb-2 text-sm font-semibold text-ink">Not on the drawing</h2>
            <MapList label="Machines not on the drawing" machines={undrawn} constraintId={constraintId} links={!kiosk} marks={marks} onSelect={kiosk ? undefined : props.onSelect} />
          </div>
        )}
      </>
    )
    : undefined;
  return (
    <>
      {!layout && (
        <Card className="mb-3 px-4 py-3 text-sm text-ink-muted">
          No floor drawing is published for this line yet, so it is shown as a list. Import the plant&apos;s CAD floor plan to draw it to scale{kiosk ? "." : <>, or <Link className="underline" href={`/lines/${encodeURIComponent(lineId)}/draft-layout`}>draft a map from the machine list</Link>.</>}
        </Card>
      )}
      <LineView lineId={lineId} layout={layout} machines={rows} constraintId={constraintId} kiosk={kiosk} picture={picture} marks={marks} at={at} />
      {kiosk && !layout && <MapList label="Machines in flow order" machines={rows} constraintId={constraintId} links={false} marks={marks} />}
      <Legend />
    </>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const kiosk = query.get("kiosk") === "1";
  const { ctx, lineName, mock, layout, live, order, error } = useLineMap(id, sampleCount(query.get("sample")));

  const overlays = useMapOverlays(id, live.data?.data.machines.map((m) => m.id) ?? [], mock);

  // The TV keeps its last frame through a network drop or a restart.
  // The same object until something is read again: a new one each render would save and redraw without end.
  const frame = useMemo(() => (live.data && layout.data ? { layout: layout.data.layout, ...live.data, lineName } : null),
    [live.data, layout.data, lineName]);
  const kept = useSnapshot(`line-map:${id}`, frame);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!kiosk) return;
    const t = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(t);
  }, [kiosk]);

  if (kiosk) {
    const d = kept.data;
    const level = kioskLevel({ online: live.error == null, fetchedAt: live.updatedAt, now });
    const savedAt = live.updatedAt ? new Date(live.updatedAt).toISOString() : kept.savedAt;
    return (
      <main data-bare-page data-kiosk data-level={level} data-theme={query.get("look") === "contrast" ? "contrast" : undefined} className="fixed inset-0 z-40 overflow-auto bg-canvas p-4"><BarePage />
        <h1 className="mb-2 text-2xl font-semibold text-ink">{d?.lineName ?? lineName}{!API_CONFIGURED && " · sample data"}</h1>
        <p role="status" className="mb-2 text-sm font-semibold text-danger">{d && level !== "live" ? staleWords("stale", savedAt) : ""}</p>
        <DraftNotice lineId={id} link={false} />
        <OrderNote order={order} machines={d?.data.machines ?? []} />
        {d ? <LineBody layout={d.layout} live={d.data} constraintId={d.constraintId} kiosk />
          : error != null ? <p className="text-xl text-ink">No signal. This screen keeps trying.</p>
            : <SkeletonRows rows={6} label="Loading line map" />}
      </main>
    );
  }

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-7xl">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Map" },
      ]} />
      <PageHeader eyebrow={line.name} title="Line map"
        description="The line drawn to scale, with what each machine is doing now. Read-only: nothing is sent to the line."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            {overlays.frame && <Badge tone="info">Replay, not live</Badge>}
            {live.paused && <Badge tone="neutral">Paused while this tab is hidden</Badge>}
            <ButtonLink size="sm" href={`/lines/${encodeURIComponent(line.id)}/map?kiosk=1`}>Floor TV view</ButtonLink>
          </div>
        } />
      <LineTabs lineId={line.id} />
      {error != null && <div className="mb-4"><ErrorNotice error={error} /></div>}
      <OverlayControls o={overlays} />
      {!overlays.frame && <OrderNote order={order} machines={live.data?.data.machines ?? []} />}
      {live.data && layout.data
        ? <LineBody layout={layout.data.layout} kiosk={false} startedAt={layout.data.at} marks={overlays.marks} at={overlays.frame ? overlays.t : undefined}
            live={overlays.frame ? { ...live.data.data, machines: overlays.frame.machines } : live.data.data}
            constraintId={overlays.frame ? overlays.frame.constraintId : live.data.constraintId} />
        : error == null ? <SkeletonRows rows={6} label="Loading line map" /> : null}
    </div>
  );
}

export function LineMapPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
