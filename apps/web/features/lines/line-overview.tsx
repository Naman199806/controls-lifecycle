"use client";
/**
 * Line › Overview (brief 103): one screen with the line's pulse, each tile linking into its section.
 * OEE today, top loss, open incidents and actions, shift status, and machines with their live state.
 * Every source is loaded on its own and best effort: a failing one shows "Not available", never blocks
 * the rest. Read only.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { listIncidents, openActionItems } from "@/features/incidents/api";
import { getLineKpis } from "@/features/kpis/api";
import { getLineLive } from "@/features/live/api";
import type { LiveState } from "@/features/live/types";
import { useLoad } from "@/features/plants/use-load";
import { getShiftOverview } from "@/features/shift/api";
import { lineHubLinks } from "@/features/machines/hub-links";
import { HubLinks } from "@/features/machines/hub-links-view";
import { lineSections } from "./tabs";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 1000) / 10}%`);

const STATE_DOT: Record<LiveState, string> = {
  running: "bg-success", stopped: "bg-danger", faulted: "bg-danger", idle: "bg-status-mature", unknown: "bg-status-unknown",
};

function Tile({ label, href, children, hint, loading }: { label: string; href: string; children: ReactNode; hint?: ReactNode; loading?: boolean }) {
  return (
    <Link href={href} className="block rounded-lg border border-line bg-surface px-4 py-3 shadow-card hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      {loading ? <div className="mt-2 h-6 w-20 animate-pulse rounded bg-surface-sunken" /> : <div className="mt-1 text-lg font-semibold tabular-nums text-ink">{children}</div>}
      {hint && !loading && <div className="mt-0.5 truncate text-xs text-ink-muted">{hint}</div>}
    </Link>
  );
}

export function LineOverview({ lineId, lineName, machines }: { lineId: string; lineName: string; machines: { id: string; name: string }[] | null }) {
  const href = Object.fromEntries(lineSections(lineId).flatMap((s) => s.subs).map((p) => [p.key, p.href]));
  const kpis = useLoad(() => getLineKpis(lineId, lineName, 1), [lineId, lineName]);
  const shift = useLoad(() => getShiftOverview(lineId, lineName), [lineId, lineName]);
  const ids = machines?.map((m) => m.id).join(",") ?? null;
  const live = useLoad(async () => (machines ? getLineLive(lineId, lineName, 0, machines) : null), [lineId, lineName, ids]);
  const work = useLoad(async () => {
    if (!machines) return null;
    const mine = new Set(machines.map((m) => m.id));
    const [incidents, actions] = await Promise.all([
      listIncidents({ status: ["open", "monitoring"] }),
      Promise.all(machines.map((m) => openActionItems(m.id).catch(() => []))),
    ]);
    return {
      incidents: incidents.items.filter((i) => i.line_id === lineId || (i.machine_id && mine.has(i.machine_id))).length,
      actions: actions.flat().length,
    };
  }, [lineId, ids]);

  const top = kpis.data?.top_losses?.[0] ?? kpis.data?.pareto_reason?.[0] ?? null;
  const current = shift.data?.current;
  const report = shift.data?.last_report;
  return (
    <section aria-label="Line overview" className="space-y-3">
      <HubLinks label="Line shortcuts" links={lineHubLinks(lineId)} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="OEE today" href={href.kpis} loading={!kpis.data && kpis.error == null}
          hint={kpis.error != null ? "Not available" : kpis.data ? `Availability ${pct(kpis.data.current.availability)}` : null}>
          {kpis.error != null ? "—" : pct(kpis.data?.current.oee)}
        </Tile>
        <Tile label="Top loss" href={href.kpis} loading={!kpis.data && kpis.error == null}
          hint={top ? `${top.machine_name ?? "Line"} · ${Math.round(top.minutes)} min` : "No downtime recorded"}>
          <span className="block truncate">{top ? top.reason_text ?? top.label : "—"}</span>
        </Tile>
        <Tile label="Open incidents and actions" href="/incidents" loading={!work.data && work.error == null}
          hint={work.data ? `${work.data.actions} open action${work.data.actions === 1 ? "" : "s"}` : work.error != null ? "Not available" : null}>
          {work.data ? work.data.incidents : "—"}
        </Tile>
        <Tile label="Shift" href={href.shift} loading={!shift.data && shift.error == null}
          hint={report ? `Last report: ${report.shift_name} · ${report.status}` : shift.data?.needs_build ? "Handover report not built yet" : shift.error != null ? "Not available" : null}>
          {current ? current.name : "Between shifts"}
        </Tile>
      </div>
      {live.data && live.data.machines.length > 0 && (
        <div className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-ink">Machines now</h2>
            <Link href={href.live} className="text-xs text-accent-strong hover:underline">Open Run › Live</Link>
          </div>
          <ul className="flex flex-wrap gap-2">
            {live.data.machines.map((m) => (
              <li key={m.id}>
                <Link href={`/machines/${encodeURIComponent(m.id)}`}
                  className="inline-flex h-9 items-center gap-2 rounded-full border border-line px-3 text-sm text-ink hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                  <span aria-hidden className={cx("size-2 rounded-full", STATE_DOT[m.state] ?? STATE_DOT.unknown)} />
                  {m.name}<span className="text-ink-muted">· {m.state_label}{m.stale ? " (stale)" : ""}</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
