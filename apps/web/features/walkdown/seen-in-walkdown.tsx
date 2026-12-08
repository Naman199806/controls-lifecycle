"use client";
/**
 * "From PLC file" next to "Seen in walkdown" when a walkdown saw something different.
 * For the device page (mount it there: see the PR integration notes) and the walkdown summary.
 * It shows provenance only; it never says a part is compatible or safe to install.
 */
import { CatalogNo, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { AiLabel } from "@/features/ingest/ui";
import { pct } from "@/features/capture/logic";
import { useLoad } from "@/features/plants/use-load";
import type { Device } from "@/lib/types";
import { deviceObservations } from "./api";
import { seenDifference, type SeenDifference } from "./logic";
import { SourceTag } from "./ui";
import { PartChip } from "@/components/parts/part-chip";

const when = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
};

export function SeenComparison({ plc, diff }: { plc: Pick<Device, "raw_catalog_number">; diff: SeenDifference }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      <div className="rounded-md bg-surface-sunken px-3 py-2">
        <SourceTag kind="plc" />
        <p className="mt-0.5"><PartChip catalog={plc.raw_catalog_number} /></p>
      </div>
      <div className="rounded-md border border-info/30 bg-info-soft px-3 py-2">
        <SourceTag kind="walkdown" />
        <p className="mt-0.5">{diff.kind === "missing" ? <span className="text-sm font-medium text-danger">Missing from cabinet</span> : <CatalogNo>{diff.seen}</CatalogNo>}</p>
        {diff.ai && (
          <p className="mt-1 flex flex-wrap items-center gap-1.5"><AiLabel />{diff.confidence != null && <span className="text-xs text-ink-muted">{pct(diff.confidence)}</span>}</p>
        )}
        <p className="mt-1 text-[11px] text-ink-muted">{diff.observed_by ? `${diff.observed_by} · ` : ""}{when(diff.observed_at)}</p>
      </div>
    </div>
  );
}

/** Loads a device's walkdown observations; renders nothing when they agree with the PLC file. */
export function SeenInWalkdown({ deviceId, plc }: { deviceId: string; plc: Pick<Device, "raw_catalog_number"> }) {
  const obs = useLoad(() => deviceObservations(deviceId), [deviceId]);
  if (obs.error) return <ErrorNotice error={obs.error} />;
  if (!obs.data) return <Skeleton className="h-16 w-full" />;
  const diff = seenDifference(plc, obs.data);
  if (!diff) return null;
  return (
    <section aria-label="Seen in walkdown" className="space-y-2">
      <p className="text-sm font-semibold text-ink">Walkdown differs from PLC file</p>
      <SeenComparison plc={plc} diff={diff} />
    </section>
  );
}
