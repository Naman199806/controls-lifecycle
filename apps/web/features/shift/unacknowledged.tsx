"use client";
/** Banner for the line Overview (brief 180): handovers signed by the outgoing supervisor and not yet acknowledged.
 *  Renders nothing when there are none. The Overview page mounts it (lead-owned; see the PR's integration notes). */
import Link from "next/link";
import { useLoad } from "@/features/plants/use-load";
import { getShiftOverview } from "./api";
import { handoverHref, needsAcknowledgement } from "./handover";

export function UnacknowledgedHandovers({ lineId, lineName }: { lineId: string; lineName: string }) {
  const ov = useLoad(() => getShiftOverview(lineId, lineName), [lineId, lineName]);
  const waiting = ov.data ? needsAcknowledgement(ov.data.reports) : [];
  if (waiting.length === 0) return null;
  return (
    <p role="status" className="rounded-md border border-accent bg-accent-soft px-3 py-2 text-sm text-ink">
      {waiting.length === 1 ? "1 handover is" : `${waiting.length} handovers are`} waiting for the incoming supervisor:{" "}
      {waiting.map((r, i) => (
        <span key={r.id}>{i > 0 && ", "}<Link className="underline" href={handoverHref(lineId, { report: r.id })}>Shift {r.shift_name} · {r.shift_day}</Link></span>
      ))}
    </p>
  );
}
