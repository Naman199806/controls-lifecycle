"use client";
/** Line › Equipment › Map (brief 310). With ?kiosk=1 it is a floor TV (brief 294): no navigation, no links, the last
 *  data kept on the screen and marked stale when the network drops, and it reconnects by itself. */
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, EmptyState, PageHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { LineTabs } from "../lines/line-tabs";
import { POLL_MS } from "../live/logic";
import type { LineLive } from "../live/types";
import { usePoll } from "../live/use-poll";
import { kioskLevel, staleWords } from "../offline/kiosk";
import { useSnapshot } from "../offline/use-snapshot";
import { OverlayControls } from "../map-overlays/controls";
import type { Marks } from "../map-overlays/types";
import { useMapOverlays } from "../map-overlays/use-overlays";
import { getLine, getPlant, listMachines } from "../plants/api";
import { SkeletonRows } from "../plants/skeleton-list";
import { useLoad } from "../plants/use-load";
import { getLayout, getMapLive } from "./api";
import { bufferFill, machineItems } from "./geometry";
import { LineMap } from "./line-map";
import { MapList } from "./map-list";
import { sampleMachines } from "./mock";
import { CONSTRAINT_RULE, CONSTRAINT_SOURCE, constraintOf, trackActive } from "./state";
import type { Layout } from "./types";
import { usePhone } from "./use-phone";

const LAYOUT_POLL_MS = 5 * 60_000;

function Legend() {
  return <p className="mt-3 text-xs text-ink-muted">{CONSTRAINT_RULE} {CONSTRAINT_SOURCE}. Buffers are filled only from a mapped buffer level.</p>;
}

function Body({ layout, live, constraintId, kiosk, startedAt, marks }: {
  layout: Layout | null; live: LineLive; constraintId: string | null; kiosk: boolean; startedAt?: number; marks?: Marks;
}) {
  const phone = usePhone() && !kiosk;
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
  return (
    <>
      {!layout && (
        <Card className="mb-3 px-4 py-3 text-sm text-ink-muted">
          No floor drawing is published for this line yet, so it is shown as a list. Import the plant&apos;s CAD floor plan to draw it to scale.
        </Card>
      )}
      {layout?.background && <p className="mb-2 text-xs text-ink-muted">The plan image behind this layout is not shown yet.</p>}
      {layout && !phone ? (
        <>
          <LineMap layout={layout} machines={live.machines} constraintId={constraintId} kiosk={kiosk} startedAt={startedAt} marks={marks} />
          {undrawn.length > 0 && (
            <div className="mt-3">
              <h2 className="mb-2 text-sm font-semibold text-ink">Not on the drawing</h2>
              <MapList label="Machines not on the drawing" machines={undrawn} constraintId={constraintId} links={!kiosk} marks={marks} />
            </div>
          )}
        </>
      ) : (
        <MapList label="Machines in flow order" machines={rows} constraintId={constraintId} links={!kiosk} marks={marks} />
      )}
      <Legend />
    </>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const kiosk = query.get("kiosk") === "1";
  // Offline build only: ?sample=60 draws that many made-up machines (speed and layout checks).
  const sample = API_CONFIGURED ? 0 : Math.min(200, Math.max(0, Number(query.get("sample")) || 0));

  const ctx = useLoad(async () => {
    const line = await getLine(id);
    const machines = API_CONFIGURED ? [] : sample ? sampleMachines(sample) : await listMachines(id);
    return { line, plant: await getPlant(line.plant_id), machines };
  }, [id, sample]);
  const lineName = ctx.data?.line.name ?? "";
  const mock = ctx.data?.machines ?? [];
  const ready = !!lineName;

  const layout = usePoll(async () => (ready ? { ...(await getLayout(id, mock)), at: performance.now() } : null),
    LAYOUT_POLL_MS, [id, ready, mock.length]);
  const active = useRef(new Map<string, number>());
  const live = usePoll(async () => {
    if (!ready) return null;
    const data = await getMapLive(id, lineName, mock);
    active.current = trackActive(active.current, data.machines);
    return { data, constraintId: constraintOf(active.current, data.machines) };
  }, POLL_MS, [id, ready, mock.length]);

  const overlays = useMapOverlays(id, live.data?.data.machines.map((m) => m.id) ?? [], mock);

  // The TV keeps its last frame through a network drop or a restart.
  const kept = useSnapshot(`line-map:${id}`,
    live.data && layout.data ? { layout: layout.data.layout, ...live.data, lineName } : null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!kiosk) return;
    const t = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(t);
  }, [kiosk]);

  const error = ctx.error ?? live.error ?? layout.error;
  if (kiosk) {
    const d = kept.data;
    const level = kioskLevel({ online: live.error == null, fetchedAt: live.updatedAt, now });
    const savedAt = live.updatedAt ? new Date(live.updatedAt).toISOString() : kept.savedAt;
    return (
      <main data-bare-page data-kiosk data-level={level} className="fixed inset-0 z-40 overflow-auto bg-canvas p-4">
        <h1 className="mb-2 text-2xl font-semibold text-ink">{d?.lineName ?? lineName}{!API_CONFIGURED && " · sample data"}</h1>
        <p role="status" className="mb-2 text-sm font-semibold text-danger">{d && level !== "live" ? staleWords("stale", savedAt) : ""}</p>
        {d ? <Body layout={d.layout} live={d.data} constraintId={d.constraintId} kiosk />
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
      {live.data && layout.data
        ? <Body layout={layout.data.layout} kiosk={false} startedAt={layout.data.at} marks={overlays.marks}
            live={overlays.frame ? { ...live.data.data, machines: overlays.frame.machines } : live.data.data}
            constraintId={overlays.frame ? overlays.frame.constraintId : live.data.constraintId} />
        : error == null ? <SkeletonRows rows={6} label="Loading line map" /> : null}
    </div>
  );
}

export function LineMapPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
