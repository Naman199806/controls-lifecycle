"use client";
/** The line's page (brief 336): shows the last 7 days' unread stretches, and nothing when there are none. */
import { useLoad } from "@/features/plants/use-load";
import { getLineKpis } from "./api";
import { GapNotice } from "./gap-notice";

export function LineGapsCard({ lineId, lineName }: { lineId: string; lineName: string }) {
  const kpis = useLoad(() => getLineKpis(lineId, lineName, 7), [lineId, lineName]);
  if (!kpis.data?.gaps?.length) return null;
  return <div className="mb-4"><GapNotice gaps={kpis.data.gaps} machines={kpis.data.gap_machines} /></div>;
}
