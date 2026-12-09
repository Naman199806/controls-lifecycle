"use client";
/** "Line main for this machine" (brief 128): the line's official guides for one machine, then the signed-in person's
 *  own drafts, labelled. Same order the troubleshoot AI and the Teams/Slack bot read them in. The machine page
 *  mounts this (a lead-owned file, see the PR's integration notes). */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { machineLineMain } from "./api";
import { orderSources, sourceBadge } from "./logic";

export function MachineLineMain({ machineId, lineId }: { machineId: string; lineId: string }) {
  const res = useLoad(() => machineLineMain(machineId), [machineId]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={3} label="Loading line main" />;
  const items = orderSources(res.data);
  return (
    <Card aria-label="Line main for this machine">
      <CardHeader title="Line main for this machine" subtitle="Official guides first. Your own drafts are labelled and only you see them."
        actions={<Link className="text-sm font-medium text-accent-strong underline" href={`/lines/${encodeURIComponent(lineId)}/hub`}>Open line main</Link>} />
      {items.length === 0 ? (
        <p className="px-4 py-3 text-sm text-ink-muted">Nothing on line main for this machine yet, or your access to this line has ended.</p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((s) => {
            const b = sourceBadge(s);
            return (
              <li key={`${s.label}-${s.library_item_id ?? s.workspace_item_id}`} className="px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-ink">{s.title}</span>
                  <Badge tone={b.tone === "warn" ? "accent" : "info"}>{b.text}</Badge>
                </div>
                {s.text && <p className="mt-1 line-clamp-3 whitespace-pre-wrap text-sm text-ink-muted">{s.text}</p>}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
