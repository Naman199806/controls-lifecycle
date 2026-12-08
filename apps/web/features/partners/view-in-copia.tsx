"use client";
/**
 * "View in Copia" for a PLC version (e.g. next to a cited rung in Troubleshoot or a diff on the changes page).
 * Renders nothing when the version did not come from Copia. Embed: <ViewInCopia versionId={v.id} />
 * (see the PR's integration notes; the host pages are owned by other briefs).
 */
import { useLoad } from "@/features/plants/use-load";
import { versionInCopia } from "./api";
import { safeUrl, shortRev } from "./logic";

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
