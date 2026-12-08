"use client";
/**
 * "View in Copia" for a PLC version (e.g. next to a cited rung in Troubleshoot or a diff on the changes page).
 * Renders nothing when the version did not come from Copia. Embed: <ViewInCopia versionId={v.id} />
 * (see the PR's integration notes; the host pages are owned by other briefs).
 */
import { useLoad } from "@/features/plants/use-load";
import { listVersions } from "@/features/plc-changes/api";
import { versionInCopia } from "./api";
import { copiaVersionFor, safeUrl, shortRev } from "./logic";

export function ViewInCopia({ versionId, compact = false }: { versionId: string; compact?: boolean }) {
  const { data } = useLoad(() => versionInCopia(versionId), [versionId]);
  const url = safeUrl(data?.url);
  if (!data || !url) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
      <a className="font-medium text-accent-strong underline-offset-2 hover:underline" href={url} target="_blank" rel="noreferrer">
        View in Copia
      </a>
      {!compact && (
        <span>
          revision <span className="font-mono">{shortRev(data.revision)}</span>
          {data.author ? <> · {data.author}</> : null}
          {data.message ? <> · {data.message}</> : null}
        </span>
      )}
    </span>
  );
}

/**
 * "View in Copia" for a cited PLC rung or routine in Troubleshoot: the machine's newest PLC version that a Copia
 * sync imported. Renders nothing when the machine has no synced version (or it did not come from Copia).
 */
export function CopiaRungLink({ machineId }: { machineId: string }) {
  const { data } = useLoad(() => listVersions(machineId).then(copiaVersionFor).catch(() => null), [machineId]);
  return data ? <ViewInCopia versionId={data} compact /> : null;
}
