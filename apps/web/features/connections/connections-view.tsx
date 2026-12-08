"use client";
/**
 * Settings › Integrations › Live connections (brief 113): one read-only connection per line, from the plant's own
 * systems (OPC UA, MQTT / Sparkplug B, PI, Canary, MES, SQL). Lists each with its status and health, and starts
 * the connect wizard.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { createConnection, listConnections } from "./api";
import { KINDS, STATUS_TEXT, agoText, kindLabel, labelProblem } from "./logic";
import type { ConnectionKind } from "./types";

export const READ_ONLY = "Read-only, outbound only: the collector on your network reads tags, topics or rows and sends them out over HTTPS. Nothing is ever written to a PLC, broker, historian or MES.";

async function allLines() {
  const plants = await listPlants();
  const lines = (await Promise.all(plants.map(async (p) => (await listLines(p.id)).map((l) => ({ ...l, plant: p.name }))))).flat();
  return lines;
}

function NewConnection({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const lines = useLoad(allLines, []);
  const [lineId, setLineId] = useState("");
  const [kind, setKind] = useState<ConnectionKind>("opcua");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const problem = label ? labelProblem(label) : null;
  const info = KINDS.find((k) => k.kind === kind)!;
  return (
    <Dialog open={open} onClose={onClose} title="Connect a line" description={READ_ONLY}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        const line = lines.data?.find((l) => l.id === lineId);
        const bad = labelProblem(label) ?? (line ? null : "Pick the line this source belongs to.");
        if (bad) { setError(new Error(bad)); return; }
        setBusy(true); setError(null);
        try {
          const c = await createConnection({ line_id: lineId, kind, endpoint_label: label.trim() }, line!.name);
          router.push(`/settings/integrations/connections?id=${encodeURIComponent(c.id)}`);
        } catch (err) { setError(err); setBusy(false); }
      }}>
        <Field label="Line">
          <Select required value={lineId} onChange={(e) => setLineId(e.target.value)} aria-label="Line">
            <option value="">Pick a line</option>
            {lines.data?.map((l) => <option key={l.id} value={l.id}>{l.plant} · {l.name}</option>)}
          </Select>
        </Field>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Source</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {KINDS.map((k) => (
              <label key={k.kind} className={`flex min-h-10 cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm ${kind === k.kind ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken"}`}>
                <input type="radio" name="kind" className="mt-1 accent-accent" checked={kind === k.kind} onChange={() => setKind(k.kind)} />
                <span><span className="block font-medium">{k.label}</span><span className="block text-xs">{k.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <Field label="Endpoint name" hint="A name people recognise. Addresses, users and passwords go in the collector's local config, never here.">
          <Input required value={label} onChange={(e) => setLabel(e.target.value)} placeholder={info.example} autoComplete="off" />
        </Field>
        {problem && <Notice tone="danger">{problem}</Notice>}
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!problem}>{busy ? "Creating" : "Continue"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function ConnectionsView() {
  const conns = useLoad(() => listConnections(), []);
  const [creating, setCreating] = useState(false);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-ink-muted"><Link className="text-accent-strong hover:underline" href="/settings/integrations">Integrations</Link> › Live connections</p>
          <h2 className="mt-1 text-sm font-semibold text-ink">Live connections</h2>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">Connect a line once: OEE, downtime, MTBF / MTTR and fault events then come from the plant&apos;s own systems every few seconds, with no file to upload.</p>
        </div>
        <Button variant="primary" onClick={() => setCreating(true)}>Connect a line</Button>
      </div>
      <Notice tone="info">{READ_ONLY}</Notice>
      <Card>
        <CardHeader title="Connections" subtitle="One per source and line" />
        {conns.error != null ? <div className="px-4 py-3"><ErrorNotice error={conns.error} /></div>
          : !conns.data ? <ListSkeleton rows={3} label="Loading connections" />
          : conns.data.length === 0 ? (
            <EmptyState title="No line is connected yet" body="Connect a line's PLC, broker, historian or MES so KPIs fill in by themselves."
              action={<Button variant="primary" onClick={() => setCreating(true)}>Connect a line</Button>} />
          ) : (
            <>
              <div className="hidden md:block">
                <Table>
                  <thead><tr><Th>Line</Th><Th>Source</Th><Th>Endpoint</Th><Th>Status</Th><Th>Signals</Th><Th>Last value</Th><Th /></tr></thead>
                  <tbody>
                    {conns.data.map((c) => (
                      <tr key={c.id}>
                        <Td className="font-medium text-ink">{c.line_name}</Td>
                        <Td>{kindLabel(c.kind)}</Td>
                        <Td>{c.endpoint_label}</Td>
                        <Td><Badge tone={STATUS_TEXT[c.status].tone}>{STATUS_TEXT[c.status].label}</Badge></Td>
                        <Td className="tabular-nums">{c.mapped}</Td>
                        <Td className="text-ink-muted">{agoText(c.last_seen)}</Td>
                        <Td><Link className="text-sm text-accent-strong hover:underline" href={`/settings/integrations/connections?id=${encodeURIComponent(c.id)}`}>Open</Link></Td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
              <ul className="divide-y divide-line md:hidden">
                {conns.data.map((c) => (
                  <li key={c.id}>
                    <Link className="flex min-h-10 flex-col gap-1 px-4 py-3" href={`/settings/integrations/connections?id=${encodeURIComponent(c.id)}`}>
                      <span className="flex items-center justify-between gap-2"><span className="font-medium text-ink">{c.line_name}</span><Badge tone={STATUS_TEXT[c.status].tone}>{STATUS_TEXT[c.status].label}</Badge></span>
                      <span className="text-xs text-ink-muted">{kindLabel(c.kind)} · {c.endpoint_label} · {c.mapped} signals · {agoText(c.last_seen)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          )}
      </Card>
      <NewConnection open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
