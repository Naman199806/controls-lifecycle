"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio } from "@/features/metric-source/format";
import { Badge, Card, EmptyState, cx } from "@/components/ui/primitives";
import {
  STATE_STYLE, formatDuration, formatValue, lastSeenText, liveDuration, sortMachines, sparkline, trendWord,
} from "./logic";
import type { LineLive, LiveMachine, LiveParameter, LiveState } from "./types";
import { troubleshootHref } from "@/features/parts/links";
import { LineAlarmPanel } from "./alarm-panel";
import { LiveKpiPanel } from "./kpi-panel";

const SOURCE: Record<string, string> = { mqtt: "MQTT", opcua: "OPC UA" };

/** Re-renders every second so "in this state for" keeps counting between polls. */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return now;
}

export function StatePill({ state, label }: { state: LiveState; label?: string }) {
  const s = STATE_STYLE[state];
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded px-2 py-0.5 text-xs font-semibold", s.pill)}>
      <span aria-hidden className="text-xs leading-none">{s.glyph}</span>
      {label ?? s.label}
    </span>
  );
}

function Sparkline({ p }: { p: LiveParameter }) {
  const w = 120, h = 32;
  const pts = sparkline(p.values, w, h);
  const trend = trendWord(p.values);
  const desc = `${p.name}: last ${p.values.length} values, ${trend ?? "no trend"}, now ${formatValue(p.last_value, p.unit)}`;
  return (
    <div className="flex items-center justify-between gap-3 py-1.5">
      <div className="min-w-0">
        <div className="truncate text-xs text-ink-muted" title={p.name}>{p.name}</div>
        <div className="text-sm font-semibold tabular-nums text-ink">{formatValue(p.last_value, p.unit)}</div>
      </div>
      {pts ? (
        <svg role="img" aria-label={desc} width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="shrink-0 text-ink-muted">
          <title>{desc}</title>
          <polyline points={pts} fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
        </svg>
      ) : <span className="text-xs text-ink-faint">No values</span>}
    </div>
  );
}

function MachineTile({ m, asOf, now, focused }: { m: LiveMachine; asOf: string; now: number; focused?: boolean }) {
  const s = STATE_STYLE[m.state];
  const dur = liveDuration(m, asOf, now);
  const down = m.state === "stopped" || m.state === "faulted";
  return (
    <Card id={`live-${m.id}`} data-focused={focused || undefined}
      className={cx("flex flex-col border-l-4 px-4 py-3", s.tile, focused && "scroll-mt-24 ring-2 ring-accent ring-offset-2 ring-offset-canvas")}
      aria-label={`${m.name}: ${m.state_label}`}>
      <div className="flex items-start justify-between gap-2">
        <Link href={m.href} className="min-w-0 truncate text-sm font-semibold text-ink hover:underline">{m.name}</Link>
        <StatePill state={m.state} label={m.state_label} />
      </div>
      {m.state !== "unknown" ? (
        <div className="mt-2 space-y-1">
          <p className="text-sm text-ink">
            {m.state_label} for <span className="font-semibold tabular-nums">{formatDuration(dur)}</span>
          </p>
          {(down || m.state === "idle") && (m.reason_text || m.reason_code) ? (
            <p className={cx("text-sm", down ? "text-ink" : "text-ink-muted")}>
              <span className="text-ink-muted">Reason: </span>
              {m.reason_text ?? m.reason_code}
              {m.reason_code && m.reason_text && <span className="ml-1 font-mono text-xs text-ink-faint">{m.reason_code}</span>}
            </p>
          ) : down ? <p className="text-sm text-ink-muted">Reason: not reported</p> : null}
          {down && (
            <Link href={troubleshootHref(m.id, m.reason_code)} className="inline-block text-xs font-medium text-ink underline underline-offset-2 hover:text-accent-strong">
              Troubleshoot{m.reason_code ? ` ${m.reason_code}` : ""}
            </Link>
          )}
          <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
            <div><dt className="text-ink-muted">Running today</dt><dd className="font-semibold tabular-nums text-ink"><MetricValue kpi="running_time" value={fromRatio(m.running_pct_today)} period="today" /></dd></div>
            <div><dt className="text-ink-muted">Stops today</dt><dd className="font-semibold tabular-nums text-ink">{m.stops_today}</dd></div>
            <div><dt className="text-ink-muted">Down today</dt><dd className="font-semibold tabular-nums text-ink">{formatDuration(m.downtime_minutes_today == null ? null : m.downtime_minutes_today * 60)}</dd></div>
          </dl>
        </div>
      ) : (
        <p className="mt-2 text-sm text-ink-muted">{m.not_known ? "Its state is in the values the collector is still sending." : "No collector reports this machine yet. Map it in the OPC UA or MQTT collector config to see it here."}</p>
      )}
      {m.parameters.length > 0 && (
        <div className="mt-3 divide-y divide-line border-t border-line">
          {m.parameters.map((p) => <Sparkline key={p.id} p={p} />)}
        </div>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-2 pt-3 text-xs text-ink-faint">
        <span>{lastSeenText(m.last_seen, asOf)}</span>
        {m.source && <span>· {SOURCE[m.source] ?? m.source}</span>}
        {m.stale && m.state !== "unknown" && <Badge tone="neutral">No recent data</Badge>}
      </div>
    </Card>
  );
}

function Counts({ data }: { data: LineLive }) {
  const items: LiveState[] = ["faulted", "stopped", "idle", "running", "unknown"];
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Machines by state">
      {items.map((k) => (
        <li key={k} className="flex items-center gap-2 rounded-md border border-line bg-surface px-3 py-1.5 text-sm">
          <StatePill state={k} />
          <span className="font-semibold tabular-nums text-ink">{data.counts[k]}</span>
        </li>
      ))}
    </ul>
  );
}

export function LiveLineView({ data, focusMachine }: { data: LineLive; focusMachine?: string | null }) {
  const now = useNow();
  if (data.machines.length === 0) {
    return <EmptyState title="No machines on this line" body="Add the line's machines, then map them in the OPC UA or MQTT collector to see live status." />;
  }
  return (
    <div className="space-y-4">
      {!data.live_connected && (
        <Card className="px-4 py-3 text-sm text-ink-muted">
          Live collectors are not connected yet. Parameter values below come from imported data.
        </Card>
      )}
      <LiveKpiPanel lineId={data.line.id} lineName={data.line.name} />
      <Counts data={data} />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {sortMachines(data.machines).map((m) => <MachineTile key={m.id} m={m} asOf={data.as_of} now={now} focused={m.id === focusMachine} />)}
      </div>
      <LineAlarmPanel lineId={data.line.id} machineNames={data.machines.map((m) => m.name)} />
      <p className="text-xs text-ink-faint">Running today: {data.running_basis}</p>
    </div>
  );
}
