"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, EmptyState, Field, PageHeader, Select, Skeleton, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getHealth, listLineChoices } from "./quality-api";
import { WINDOWS, healthIsQuiet, openFor, perHourLabel, untilLabel } from "./quality-logic";

const LINK = "text-sm font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent";

/** /alerts/health: is anyone being buried? Per person and per hour, the noisiest rules, chattering and standing alerts.
 *  The thresholds and counts come from rules.alert_quality (ISA-18.2 ideas applied to our own notifications). */
export function HealthView() {
  const [lineId, setLineId] = useState("");
  const [hours, setHours] = useState<number>(24);
  const lines = useLoad(listLineChoices, []);
  const health = useLoad(() => getHealth({ lineId: lineId || undefined, hours }), [lineId, hours]);
  const h = health.data;
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <PageHeader title="Alert health" description="Alerts only work if people still believe them. See who is getting too many, which rules are noisy, and what has been left open."
        actions={<Link className={LINK} href="/alerts/settings">Alert settings</Link>} />
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Where">
          <Select aria-label="Where" value={lineId} onChange={(e) => setLineId(e.target.value)}>
            <option value="">Whole plant</option>
            {(lines.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </Select>
        </Field>
        <Field label="Period">
          <Select aria-label="Period" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {WINDOWS.map((w) => <option key={w.hours} value={w.hours}>{w.label}</option>)}
          </Select>
        </Field>
      </div>
      {health.error != null && <ErrorNotice error={health.error} />}
      {h == null && health.error == null && <div className="space-y-3"><Skeleton className="h-20" /><Skeleton className="h-40" /></div>}
      {h && (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat label="Chattering rules" value={h.chattering.length} tone={h.chattering.length ? "danger" : undefined} hint="More fires an hour than the line allows" />
            <Stat label="Standing alerts" value={h.standing.length} tone={h.standing.length ? "danger" : undefined} hint="Open for over 24 hours" />
            <Stat label="People over target" value={h.people.filter((p) => p.over_target).length} hint={`More than ${h.target_per_hour} an hour`} />
            <Stat label="Muted rules" value={h.muted.length} hint="Silenced for a set time, with a reason" />
          </div>
          {healthIsQuiet(h) && <EmptyState title="Nothing to tune" body="No alerts in this period. When rules fire, the busiest people and noisiest rules show here." />}

          <Card aria-label="Alerts per person per hour" className="overflow-x-auto">
            <CardHeader title="Alerts per person per hour" subtitle={`Target: at most ${h.target_per_hour} an hour. Counts every time a rule fired for them, in the period.`} />
            {h.people.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">No alerts sent in this period.</p> : (
              <Table>
                <thead><tr><Th>Person</Th><Th>Alerts</Th><Th>Rate</Th><Th>Status</Th></tr></thead>
                <tbody>
                  {h.people.map((p) => (
                    <tr key={p.user_id}>
                      <Td>{p.name}</Td><Td>{p.alerts}</Td><Td>{perHourLabel(p.per_hour)}</Td>
                      <Td>{p.over_target ? <Badge tone="danger">Too many</Badge> : <Badge tone="success">Manageable</Badge>}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Card>

          <Card aria-label="Noisiest rules" className="overflow-x-auto">
            <CardHeader title="Top 10 noisiest rules" subtitle="The rules that fired most. Raise the threshold or group repeats to quiet them." />
            {h.noisiest.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">No rule has fired in this period.</p> : (
              <Table>
                <thead><tr><Th>Rule</Th><Th>Line</Th><Th>Fires</Th><Th><span className="sr-only">Tune</span></Th></tr></thead>
                <tbody>
                  {h.noisiest.map((n) => (
                    <tr key={`${n.kind}-${n.line_id}`}>
                      <Td>{n.label}</Td><Td>{n.line_name}</Td><Td>{n.count}</Td>
                      <Td><Link className={LINK} href={n.tune_link} aria-label={`Tune this rule: ${n.label} on ${n.line_name}`}>Tune this rule</Link></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Card>

          <Card aria-label="Chattering rules" className="overflow-x-auto">
            <CardHeader title="Chattering rules" subtitle="Fired more often than the line's limit in the last hour. Usually a sensor or a threshold set too tight." />
            {h.chattering.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">Nothing is chattering right now.</p> : (
              <Table>
                <thead><tr><Th>Rule</Th><Th>Line</Th><Th>Last hour</Th><Th><span className="sr-only">Tune</span></Th></tr></thead>
                <tbody>
                  {h.chattering.map((c) => (
                    <tr key={`${c.kind}-${c.line_id}`}>
                      <Td>{c.label} <Badge tone="danger">Chattering</Badge></Td><Td>{c.line_name}</Td><Td>{c.fires_last_hour} fires</Td>
                      <Td><Link className={LINK} href={c.tune_link} aria-label={`Tune this rule: ${c.label} on ${c.line_name}`}>Tune this rule</Link></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Card>

          <Card aria-label="Standing alerts" className="overflow-x-auto">
            <CardHeader title="Standing alerts" subtitle="Still open after 24 hours. Someone should acknowledge, fix or resolve them, or the rule is wrong." />
            {h.standing.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">No alert has been left open over 24 hours.</p> : (
              <Table>
                <thead><tr><Th>Rule</Th><Th>Line</Th><Th>With</Th><Th>Open for</Th><Th><span className="sr-only">Tune</span></Th></tr></thead>
                <tbody>
                  {h.standing.map((s) => (
                    <tr key={s.id}>
                      <Td>{s.label}</Td><Td>{s.line_name}</Td><Td>{s.recipient}</Td><Td>{openFor(s.open_hours)}</Td>
                      <Td><Link className={LINK} href={s.tune_link} aria-label={`Tune this rule: ${s.label} on ${s.line_name}`}>Tune this rule</Link></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Card>

          <Card aria-label="Muted rules" className="space-y-1 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Muted rules</h2>
            {h.muted.length === 0 ? <p className="text-sm text-ink-muted">No rule is muted.</p> : (
              <ul className="space-y-1">
                {h.muted.map((m) => (
                  <li key={m.id} className="text-sm text-ink">
                    <Badge tone="info">Muted</Badge> {m.label}{m.line_name ? ` on ${m.line_name}` : ""} until {untilLabel(m.muted_until)}. <span className="text-ink-muted">Why: {m.reason}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <p className="text-xs text-ink-faint">{h.source}</p>
        </>
      )}
    </div>
  );
}
