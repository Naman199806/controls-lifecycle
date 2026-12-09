"use client";
/** The embeddable line panel: the line's machines, down machines first. Each opens its fault-to-fix card with the
 *  same line token. Fits a Teams tab or CMMS side panel. View only. */
import Link from "next/link";
import { Skeleton } from "@/components/ui/primitives";
import { getEmbedLine } from "./api";
import { REFRESH_MS, embedPath, severityLabel, sinceLabel } from "./logic";
import { panelError } from "./machine-panel";
import { Block, Footnote, PanelHeader, PanelMessage, PanelShell } from "./panel-ui";
import type { EmbedLine } from "./types";
import { usePoll } from "./use-poll";

export function LinePanelView({ data, token }: { data: EmbedLine; token: string }) {
  const down = data.machines.filter((m) => m.open_faults > 0).length;
  return (
    <>
      <PanelHeader title={data.line_name} sub={data.plant_name}
        updated={new Date(data.fetched_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })} />
      <Block title={down ? `${down} of ${data.machines.length} machines with open faults` : "No open faults on this line"}
        tone={down ? "danger" : undefined}>
        {data.machines.length === 0 ? <p className="text-ink-muted">No machines on this line yet.</p> : (
          <ul className="divide-y divide-line">
            {data.machines.map((m) => (
              <li key={m.id}>
                <Link href={embedPath("machine", m.id, token)}
                  className="flex min-h-11 items-center justify-between gap-2 py-2 hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent">
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-ink">{m.name}</span>
                    {m.top_title ? (
                      <span className="block truncate text-xs text-ink-muted">
                        {m.top_code && <span className="font-mono">{m.top_code}</span>}{m.top_code ? " · " : ""}{m.top_title}
                        {m.top_started_at ? ` · ${sinceLabel(m.top_started_at)}` : ""}
                      </span>
                    ) : <span className="block text-xs text-ink-muted">Running · no open faults</span>}
                  </span>
                  {m.open_faults > 0
                    ? <span className="shrink-0 rounded border border-danger px-1.5 py-0.5 text-xs font-semibold text-danger">{severityLabel(m.top_severity)} · {m.open_faults}</span>
                    : <span className="shrink-0 text-xs text-ink-faint">OK</span>}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Block>
      <Footnote />
    </>
  );
}

export function LinePanel({ lineId, token, parent }: { lineId: string; token: string; parent: string | null }) {
  const { data, error } = usePoll(() => getEmbedLine(lineId, token, parent), REFRESH_MS);
  if (!data && error) return <PanelMessage {...panelError(error)} />;
  return (
    <PanelShell label="Racklore line panel">
      {data ? <LinePanelView data={data} token={token} /> : (
        <div aria-label="Loading line" className="space-y-3">
          <Skeleton className="h-10 w-48" />
          <Skeleton className="h-48 w-full" />
        </div>
      )}
    </PanelShell>
  );
}
