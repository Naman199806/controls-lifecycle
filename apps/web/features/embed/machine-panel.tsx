"use client";
/** The embeddable fault-to-fix card for one machine: open faults (meaning, manual page, PLC rung), last fixes,
 *  spares on the shelf, approved SOPs. Fits a 360 px CMMS side panel; two columns from 640 px. View only. */
import { ApiError } from "@/lib/api";
import { Skeleton } from "@/components/ui/primitives";
import { getEmbedMachine } from "./api";
import { CopyRackloreLink } from "./copy-link";
import { REFRESH_MS, severityLabel, shelfText, sinceLabel } from "./logic";
import { Block, Cite, Footnote, PanelHeader, PanelMessage, PanelShell } from "./panel-ui";
import type { EmbedMachine } from "./types";
import { usePoll } from "./use-poll";

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "");
const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

export function panelError(error: unknown): { title: string; body: string } {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return { title: "This Racklore link no longer works", body: "It was revoked or has expired. Ask an engineer for a new panel link." };
  if (status === 403) return { title: "Not available here", body: "This link is for another machine, or this site is not on the link's allowed list." };
  if (status === 429) return { title: "Too many refreshes", body: "The panel will try again in a minute." };
  return { title: "Cannot reach Racklore", body: "Check the network. The panel retries every 30 seconds." };
}

export function MachinePanelView({ data, origin }: { data: EmbedMachine; origin?: string }) {
  const m = data.machine;
  return (
    <>
      <PanelHeader title={m.name} sub={`${m.plant_name} · ${m.line_name}`} updated={clock(data.fetched_at)} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Block title="Open faults" count={data.open_faults.length} tone={data.open_faults.length ? "danger" : undefined}>
          {data.open_faults.length === 0 ? <p className="text-ink-muted">No open faults on this machine.</p> : (
            <ul className="divide-y divide-line">
              {data.open_faults.map((f) => (
                <li key={f.id} className="py-2 first:pt-0 last:pb-0">
                  <p className="font-semibold text-ink">
                    {f.fault_code && <span className="mr-1.5 font-mono">{f.fault_code}</span>}{f.title}
                  </p>
                  <p className="text-xs text-ink-muted">{severityLabel(f.severity)} · {sinceLabel(f.started_at)}</p>
                  {f.meaning && <p className="mt-1.5 text-ink">{f.meaning}</p>}
                  {f.remedy && <p className="mt-1 text-ink"><span className="font-medium">Fix: </span>{f.remedy}</p>}
                  {f.manual && <Cite>{f.manual}{f.page ? `, p. ${f.page}` : ""}</Cite>}
                  {f.rung && (
                    <div className="mt-1.5 rounded-md bg-surface-sunken px-2 py-1.5">
                      <p className="text-xs font-medium text-ink">PLC: {f.rung.citation}</p>
                      {f.rung.comment && <p className="text-xs text-ink-muted">{f.rung.comment}</p>}
                      <p className="mt-0.5 break-all font-mono text-[11px] text-ink">{f.rung.text}</p>
                    </div>
                  )}
                  <CopyRackloreLink compact className="mt-2" machineId={m.id} faultCode={f.fault_code} origin={origin} />
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Spares" count={data.spares.length}>
          {data.spares.length === 0 ? <p className="text-ink-muted">No parts known for this machine yet.</p> : (
            <ul className="divide-y divide-line">
              {data.spares.map((p) => (
                <li key={p.raw_catalog_number} className="flex flex-wrap items-baseline justify-between gap-x-2 py-1.5">
                  <span className="font-mono text-xs text-ink">{p.raw_catalog_number}</span>
                  <span className={p.on_shelf > 0 ? "text-xs font-semibold text-success" : "text-xs font-semibold text-danger"}>
                    {shelfText(p.on_shelf, p.locations)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Last fixes" count={data.fixes.length}>
          {data.fixes.length === 0 ? <p className="text-ink-muted">No fixes recorded yet.</p> : (
            <ol className="divide-y divide-line">
              {data.fixes.map((f) => (
                <li key={`${f.source}-${f.id}`} className="py-1.5">
                  <p className="text-ink">{f.fix}</p>
                  <p className="text-xs text-ink-muted">{f.title}{f.fault_code ? ` · ${f.fault_code}` : ""}{f.done_at ? ` · ${day(f.done_at)}` : ""}</p>
                </li>
              ))}
            </ol>
          )}
        </Block>

        {data.sops.length > 0 && (
          <Block title="Procedures" count={data.sops.length}>
            <ul className="list-disc space-y-1 pl-4">
              {data.sops.map((s) => <li key={s.id} className="text-ink">{s.title}{s.fault_code ? <span className="text-ink-muted"> · {s.fault_code}</span> : null}</li>)}
            </ul>
          </Block>
        )}
      </div>
      <div className="flex flex-wrap items-start gap-2">
        <a href={data.app_path} target="_blank" rel="noopener"
          className="inline-flex min-h-10 items-center rounded-md bg-accent px-3 text-sm font-semibold text-accent-ink hover:bg-accent-strong hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
          Open in Racklore
        </a>
        <CopyRackloreLink machineId={m.id} origin={origin} />
      </div>
      <Footnote />
    </>
  );
}

export function MachinePanel({ machineId, token, parent }: { machineId: string; token: string; parent: string | null }) {
  const { data, error } = usePoll(() => getEmbedMachine(machineId, token, parent), REFRESH_MS);
  if (!data && error) return <PanelMessage {...panelError(error)} />;
  return (
    <PanelShell label="Racklore machine panel">
      {data ? <MachinePanelView data={data} /> : (
        <div aria-label="Loading machine" className="space-y-3">
          <Skeleton className="h-10 w-48" />
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full" />)}
        </div>
      )}
    </PanelShell>
  );
}
