"use client";
/** Admin › Health (brief 279): what the internal team checks before the plant calls. Errors with their request ids,
 *  the synthetic checks, and one row per tenant: connections, collector, error rate, slowest pages. Fixed rules
 *  decide each status (services/api/src/api/core/tenant_health.py); nothing here is an AI guess. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useState } from "react";
import { useLoad } from "@/features/plants/use-load";
import { getAdminHealth } from "./api";
import { LEVEL_LABEL, LEVEL_TONE, ago, oldestLine, percent, slowestLine } from "./logic";
import type { AdminHealth, ErrorGroup, Level, SyntheticRun, TenantHealth } from "./types";

const Dot = ({ level }: { level: Level }) => <Badge tone={LEVEL_TONE[level]}>{LEVEL_LABEL[level]}</Badge>;

function Tenants({ rows, now }: { rows: TenantHealth[]; now: number }) {
  if (!rows.length) return <EmptyState title="No tenants yet" body="Each plant that signs in shows up here." />;
  return (
    <Table caption="Health by tenant">
      <thead><tr><Th>Plant</Th><Th>Status</Th><Th>Connections</Th><Th>Collector last seen</Th><Th>Error rate</Th><Th>Slowest page</Th><Th>Oldest raw reading</Th></tr></thead>
      <tbody>
        {rows.map((t) => (
          <tr key={t.tenant_id}>
            <Td className="font-medium">{t.name}</Td>
            <Td><Dot level={t.status} /></Td>
            <Td><span title={t.parts.connections.line}>{t.connections.on ? `${t.connections.fresh}/${t.connections.on} fresh` : "none on"}</span>
              <div className="text-xs text-ink-muted">{t.parts.connections.line}</div></Td>
            <Td><span title={t.parts.collector.line}>{ago(t.collector_last_seen, now)}</span>
              <div className="text-xs text-ink-muted">{t.parts.collector.line}</div></Td>
            <Td>{percent(t.error_rate)}<div className="text-xs text-ink-muted">{t.parts.errors.line}</div></Td>
            <Td>{slowestLine(t.slowest)}<div className="text-xs text-ink-muted">{t.parts.pages.line}</div></Td>
            <Td>{t.parts.retention.status === "bad" ? <Dot level="bad" /> : oldestLine(t.retention, now)}
              <div className="text-xs text-ink-muted">{t.parts.retention.line}</div></Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Errors({ groups, now }: { groups: ErrorGroup[]; now: number }) {
  if (!groups.length) return <EmptyState title="No errors reported" body="API and browser errors show here, grouped, with the request id to search the logs for." />;
  return (
    <Table caption="Error groups">
      <thead><tr><Th>Where</Th><Th>Error</Th><Th>Count</Th><Th>Last seen</Th><Th>Request id</Th></tr></thead>
      <tbody>
        {groups.map((g) => (
          <tr key={g.fingerprint}>
            <Td><Badge tone={g.source === "api" ? "danger" : "info"}>{g.source === "api" ? "API" : "Browser"}</Badge> <span className="font-mono text-xs">{g.route}</span></Td>
            <Td><span className="font-medium">{g.error_type}</span><div className="text-xs text-ink-muted">{g.message}</div></Td>
            <Td className="tabular-nums">{g.count}</Td>
            <Td>{ago(g.last_seen, now)}</Td>
            <Td className="font-mono text-xs">{g.request_ids[g.request_ids.length - 1] ?? "none"}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Synthetic({ runs, stale, now }: { runs: SyntheticRun[]; stale: boolean; now: number }) {
  const last = runs[0];
  return (
    <Card>
      <CardHeader title="Synthetic checks" subtitle="A robot user signs in every 5 minutes, opens the top pages and checks the data is fresh." />
      {!last
        ? <p className="px-4 py-3 text-sm text-ink-muted">No run reported yet. Start the checker (ops/synthetic/README.md).</p>
        : (
          <div className="px-4 py-3 text-sm">
            <p>Last run {ago(last.at, now)}: <Badge tone={last.ok ? "success" : "danger"}>{last.ok ? "all passed" : "failed"}</Badge>
              {stale && <span className="ml-2 text-danger">No run for over 15 minutes: the checker itself may be down.</span>}</p>
            <ul className="mt-2 divide-y divide-line">
              {last.checks.map((c) => (
                <li key={c.name} className="flex flex-wrap justify-between gap-2 py-1.5">
                  <span>{c.ok ? "Passed" : "Failed"}: {c.name}</span>
                  <span className="text-ink-muted">{c.detail} · {Math.round(c.ms)} ms</span>
                </li>
              ))}
            </ul>
          </div>
        )}
    </Card>
  );
}

function Body({ h }: { h: AdminHealth }) {
  const now = Date.parse(h.generated_at);
  const bad = h.tenants.filter((t) => t.status === "bad").length;
  const warn = h.tenants.filter((t) => t.status === "warn").length;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Overall" value={LEVEL_LABEL[h.status]} tone={h.status === "bad" ? "danger" : undefined} />
        <Stat label="Plants to act on" value={bad} tone={bad ? "danger" : undefined} hint={warn ? `${warn} need a look` : undefined} />
        <Stat label="Error reports" value={h.error_total} hint="Since this API instance started" />
        <Stat label="Synthetic" value={h.synthetic_stale ? "No recent run" : h.synthetic[0]?.ok ? "Passing" : "Failing"} tone={h.synthetic_stale || !h.synthetic[0]?.ok ? "danger" : undefined} />
      </div>
      <Synthetic runs={h.synthetic} stale={h.synthetic_stale} now={now} />
      <section aria-labelledby="tenants-h"><h2 id="tenants-h" className="mb-2 text-sm font-semibold text-ink">Plants</h2><Tenants rows={h.tenants} now={now} /></section>
      <section aria-labelledby="errors-h"><h2 id="errors-h" className="mb-2 text-sm font-semibold text-ink">Errors</h2><Errors groups={h.errors} now={now} /></section>
    </div>
  );
}

export function HealthView() {
  const { data, error, reload } = useLoad(getAdminHealth, []);
  const [checked, setChecked] = useState(false);
  return (
    <div>
      <PageHeader title="Health checks" description="Know about an error, a stale connection or a slow page before the plant calls."
        actions={<span className="flex items-center gap-2">{checked && <span role="status" className="text-xs text-ink-muted">Checked just now</span>}<Button size="sm" onClick={() => { setChecked(true); reload(); }}>Refresh</Button></span>} />
      {error ? <ErrorNotice error={error} /> : data ? <Body h={data} /> : <SkeletonRows rows={4} />}
    </div>
  );
}
