"use client";
import { useEffect, useState } from "react";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { getLineAlarms } from "./alarm-api";
import {
  BAND_STYLE, decide, floodText, formatRate, orderSuggestions, sharePct, standingText, suggestionLine, topSummary,
} from "./alarm-logic";
import type { LineAlarms } from "./alarm-types";

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums text-ink">{value}</dd>
      {hint && <dd className="text-xs text-ink-faint">{hint}</dd>}
    </div>
  );
}

export function AlarmPanel({ data, onDecide }: { data: LineAlarms; onDecide?: (stopId: string, state: "confirmed" | "dismissed") => void }) {
  const [list, setList] = useState(data.suggestions);
  const k = data.kpis;
  const band = BAND_STYLE[k.rate_band];
  const top = topSummary(k.top);
  const act = (id: string, state: "confirmed" | "dismissed") => { setList((l) => decide(l, id, state)); onDecide?.(id, state); };

  return (
    <Card aria-label="Alarms" className="space-y-4 px-4 py-3">
      <CardHeader title="Alarms" subtitle={`${data.source_label}, last ${k.window_hours} hours. Read from the HMI; nothing is acknowledged from here.`} />
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Tile label="Alarm rate" value={formatRate(k.rate_per_hour)} hint={`${band.glyph} ${band.label}: ${band.note}`} />
        <Tile label="Busiest 10 minutes" value={String(k.peak_10min)} hint="alarms; more than 10 is a flood" />
        <Tile label="Alarm floods" value={floodText(k.flood_count, k.flood_minutes)} />
        <Tile label="Standing alarms" value={String(k.standing.length)} hint="active for more than 24 h" />
      </dl>

      {(k.standing.length > 0 || k.chattering.length > 0) && (
        <ul className="space-y-1 text-sm text-ink">
          {k.standing.map((s) => (
            <li key={`s-${s.key}`}><Badge tone="info">Standing</Badge> {s.text} <span className="text-ink-muted">active for {standingText(s.hours)}</span></li>
          ))}
          {k.chattering.map((c) => (
            <li key={`c-${c.key}`}><Badge tone="info">Chattering</Badge> {c.text} <span className="text-ink-muted">{c.count} times</span></li>
          ))}
        </ul>
      )}

      {k.top.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold text-ink">Alarms that fire most</h3>
          <ol className="mt-1 divide-y divide-line text-sm">
            {k.top.map((r) => (
              <li key={r.key} className="flex items-center justify-between gap-3 py-1.5">
                <span className="min-w-0 truncate text-ink" title={r.text}>{r.text}</span>
                <span className="shrink-0 tabular-nums text-ink-muted">{r.count} · {sharePct(r.share)}</span>
              </li>
            ))}
          </ol>
          {top && <p className="mt-1 text-xs text-ink-muted">{top}</p>}
        </div>
      )}

      <div>
        <h3 className="text-sm font-semibold text-ink">Stop reasons from alarms</h3>
        {list.length === 0 ? (
          <p className="mt-1 text-sm text-ink-muted">No stops with a matching alarm in this period.</p>
        ) : (
          <ul className="mt-1 divide-y divide-line">
            {orderSuggestions(list).map((s) => (
              <li key={s.stop_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <div className="min-w-0">
                  <p className="text-ink"><span className="font-semibold">{s.machine_name}</span> stopped at {new Date(s.stop_started_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</p>
                  <p className="text-ink-muted">First alarm: {suggestionLine(s)}</p>
                </div>
                {s.state === "pending" ? (
                  <div className="flex gap-2">
                    {s.suggested_reason && <Button size="sm" onClick={() => act(s.stop_id, "confirmed")}>Use this reason</Button>}
                    <Button size="sm" variant="ghost" onClick={() => act(s.stop_id, "dismissed")}>Not this alarm</Button>
                  </div>
                ) : <Badge tone="neutral">{s.state === "confirmed" ? "Confirmed" : "Dismissed"}</Badge>}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-1 text-xs text-ink-faint">A suggestion is a proposal from the alarm text. A person confirms or changes the reason.</p>
      </div>
    </Card>
  );
}

/** Loads the line's alarm views and shows them; nothing while there are none to show. */
export function LineAlarmPanel({ lineId, machineNames }: { lineId: string; machineNames: string[] }) {
  const [data, setData] = useState<LineAlarms | null>(null);
  const names = machineNames.join("|");
  useEffect(() => {
    let alive = true;
    getLineAlarms(lineId, names ? names.split("|") : []).then((d) => { if (alive) setData(d); }, () => { if (alive) setData(null); });
    return () => { alive = false; };
  }, [lineId, names]);
  return data ? <AlarmPanel key={data.as_of} data={data} /> : null;
}
