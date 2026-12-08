"use client";
/** Dashboard tile "Top opportunity": the open proposal with the best worst-case 3-year net (estimated by
 *  rules.payback). Loaded on its own so a missing proposals service never blocks the overview.
 *  Render it next to the KPI tiles in components/dashboard/dashboard-view.tsx (see the PR's integration notes). */
import Link from "next/link";
import { Badge, Card } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getTopOpportunity } from "./api";
import { CATEGORY_LABEL, HORIZON_LABEL, formatRange, paybackText } from "./logic";

export function TopOpportunityTile({ tenantKey }: { tenantKey: string | null }) {
  const { data, error } = useLoad(() => getTopOpportunity(), [tenantKey]);
  if (error != null || !data?.proposal) return null;          // no proposals yet: no tile
  const p = data.proposal;
  return (
    <Card className="px-4 py-3" data-tour="top-opportunity">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-ink-muted">Top opportunity</span>
        <Badge tone={p.horizon === "short" ? "info" : "accent"}>{HORIZON_LABEL[p.horizon]}</Badge>
        <Badge>{CATEGORY_LABEL[p.category]}</Badge>
      </div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-3">
        <span className="text-2xl font-semibold tabular-nums text-ink">{formatRange(p.payback.net_3yr)}</span>
        <span className="text-xs text-ink-faint">3-year net, estimated · payback {paybackText(p.payback.payback_months)}</span>
      </div>
      <div className="mt-0.5 truncate text-sm text-ink">
        {data.href ? <Link href={data.href} className="hover:underline">{p.title}</Link> : p.title}
      </div>
      <div className="truncate text-xs text-ink-faint">Attacks {p.loss.label}</div>
    </Card>
  );
}
