"use client";
/** The line map on the line overview (brief 196): stations and machines in flow order, bottleneck highlighted.
 *  Nothing is shown until the line has a station; then a link edits it in Setup. */
import Link from "next/link";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getSetup } from "./api";
import { EditMapLink, LineMap } from "./line-map";

export function LineMapCard({ lineId }: { lineId: string }) {
  const setup = useLoad(() => getSetup(lineId), [lineId]);
  if (setup.error != null) return null;
  if (!setup.data) return <Skeleton className="mb-5 h-[46px]" />;
  const s = setup.data;
  if (s.stations.length === 0) {
    return (
      <p className="mb-5 rounded-lg border border-dashed border-line-strong bg-surface px-4 py-3 text-sm text-ink-muted">
        This line has no stations yet. <Link className="font-medium text-accent hover:underline" href={`/lines/${encodeURIComponent(lineId)}/setup`}>Set up the line</Link> to see its flow here.
      </p>
    );
  }
  return (
    <section aria-labelledby="line-map-h" className="mb-5 min-w-0 rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 id="line-map-h" className="text-sm font-semibold text-ink">Line map{s.sample ? <span className="ml-2 font-normal text-ink-muted">(sample)</span> : null}</h2>
        <EditMapLink lineId={lineId} />
      </div>
      <LineMap stations={s.stations} />
    </section>
  );
}
