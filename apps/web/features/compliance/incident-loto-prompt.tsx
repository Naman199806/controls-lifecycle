"use client";
/** "Hands-on work: record a lockout" on an incident (brief 101). Fixed rule loto.hands_on.v1, cited; it prompts a
 *  person and never blocks or approves work. For the incident page (brief 88 owns it: integration note). */
import { ButtonLink } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getIncidentLoto } from "./api";
import { LotoStatusBadge } from "./loto-view";

const enc = encodeURIComponent;

export function IncidentLotoPrompt({ incidentId, lineId }: { incidentId: string; lineId: string | null }) {
  const { data } = useLoad(() => getIncidentLoto(incidentId), [incidentId]);
  if (!data) return null;
  const href = lineId ? `/lines/${enc(lineId)}/loto?incident=${enc(incidentId)}` : null;
  if (data.records.length > 0) {
    const r = data.records[0];
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface px-3 py-2 text-sm">
        <LotoStatusBadge status={r.status} /><span className="text-ink-muted">Lockout recorded for this incident.</span>
        {lineId && <ButtonLink size="sm" variant="ghost" href={`/lines/${enc(lineId)}/loto/${enc(r.id)}`}>Open record</ButtonLink>}
      </div>
    );
  }
  if (!data.prompt.needed) return null;
  const step = data.prompt.hands_on[0];
  return (
    <div role="status" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm">
      <p className="font-semibold text-ink"><span aria-hidden>■ </span>Hands-on work: record a lockout</p>
      <p className="mt-0.5 text-ink">
        The timeline says &ldquo;{step.text}&rdquo;. Isolate and lock out the energy sources before anyone reaches in.
      </p>
      <p className="mt-1 text-xs text-ink-muted">Rule {data.prompt.rule} · {data.prompt.source}</p>
      {href && <div className="mt-2"><ButtonLink size="sm" variant="primary" href={href}>Record a lockout</ButtonLink></div>}
    </div>
  );
}
