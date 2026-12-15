"use client";
/** Trust badge (brief 214): trusted / check this (with the reason) / not enough data, next to a KPI.
 *  A KPI computed across a gap shows the gap; nothing is filled in. */
import Link from "next/link";
import { Badge } from "@/components/ui/primitives";
import { TRUST_LABEL, TRUST_TONE, gapText, trustSummary } from "./logic";
import type { Trust } from "./types";

export function TrustBadge({ trust, kpi }: { trust: Trust | null | undefined; kpi?: string }) {
  if (!trust) return null;
  const summary = trustSummary(trust);
  return (
    <span data-trust={trust.status} data-trust-kpi={kpi} title={summary} aria-label={`${kpi ? `${kpi}: ` : ""}${summary}`}>
      <Badge tone={TRUST_TONE[trust.status]}>{TRUST_LABEL[trust.status]}</Badge>
    </span>
  );
}

/** The badge with its reason and gaps spelled out, and the way to the data health page. */
export function TrustNote({ trust, lineId, kpi }: { trust: Trust | null | undefined; lineId: string; kpi?: string }) {
  if (!trust || trust.status === "trusted") return trust ? <TrustBadge trust={trust} kpi={kpi} /> : null;
  return (
    <div className="space-y-1 text-xs text-ink-muted" data-trust-note={trust.status}>
      <TrustBadge trust={trust} kpi={kpi} />
      <ul className="list-disc pl-4">
        {trust.reasons.map((r) => <li key={r}>{r}</li>)}
        {trust.gaps.map((g) => <li key={g.start}>{gapText(g)}</li>)}
      </ul>
      <Link href={`/lines/${encodeURIComponent(lineId)}/data-health`} className="font-medium text-accent-strong underline">See the data health</Link>
    </div>
  );
}
