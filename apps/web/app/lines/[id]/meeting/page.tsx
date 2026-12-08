"use client";
/** Daily meeting board (SQDC) for one line (brief 93). ?view=tv is the meeting-room screen: big type, no forms,
 *  refreshes every minute. Works on a phone too: tiles stack two by two. */
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getMeetingBoard } from "@/features/shift/api";
import { isBigScreen, meetingHref, shiftHref } from "@/features/shift/logic";
import { MeetingBoardView } from "@/features/shift/meeting-board";
import { API_CONFIGURED } from "@/lib/api";

const TV_REFRESH_MS = 60_000;

function MeetingInner() {
  const { id } = useParams<{ id: string }>();
  const big = isBigScreen(useSearchParams().get("view"));
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const board = useLoad(() => (lineName ? getMeetingBoard(id, lineName) : Promise.resolve(null)), [id, lineName]);
  const reload = board.reload;

  useEffect(() => {
    if (!big) return;
    const t = setInterval(reload, TV_REFRESH_MS);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [big]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const body = board.error != null ? <ErrorNotice error={board.error} />
    : !board.data ? <SkeletonRows rows={8} label="Loading the meeting board" />
    : <MeetingBoardView board={board.data} big={big} onReload={reload} />;

  if (big) {
    return (
      <div className="mx-auto max-w-[1800px]">
        <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-lg text-ink-muted">{plant.name} · daily meeting · {board.data?.today ?? ""}</p>
            <h1 className="text-4xl font-semibold text-ink">{line.name}</h1>
          </div>
          <ButtonLink href={meetingHref(line.id)} size="sm">Leave big screen</ButtonLink>
        </header>
        {body}
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Daily meeting" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Daily meeting`}
        description="Safety, Quality, Delivery, Cost against the thresholds this line set. Red and green come from fixed rules."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <ButtonLink href={shiftHref(line.id)}>Shift handover</ButtonLink>
            <ButtonLink href={meetingHref(line.id, "tv")} variant="primary">Big screen</ButtonLink>
          </div>
        } />
      <LineTabs lineId={line.id} />
      {body}
    </div>
  );
}

export default function LineMeetingPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><MeetingInner /></Suspense>;
}
