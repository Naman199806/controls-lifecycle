"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { FormField } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Button, Card, cx, EmptyState, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, CopyField, Dialog, Notice } from "@/features/tenants/settings-ui";
import { createWebhook, deleteWebhook, listDeliveries, listWebhooks, replayDelivery, setWebhookActive } from "./api";
import { EVENTS, examples, sortDeliveries, statusLabel, statusTone, validateWebhook } from "./logic";
import { operations, type RefOp, type Spec } from "./reference";
import type { Delivery, Webhook } from "./types";

/** Visible text "Copy" is the start of the accessible name, as the label-in-name rule asks. */
function CopyExample({ value, title }: { value: string; title: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button size="sm" variant="ghost" aria-label={`${copied ? "Copied" : "Copy"} example: ${title}`} onClick={async () => {
      try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* clipboard unavailable */ }
    }}>{copied ? "Copied" : "Copy"}</Button>
  );
}

const insecureOk = process.env.NODE_ENV !== "production";

function SubscribeDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const [events, setEvents] = useState<string[]>(["stop.ended"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<{ secret: string; url: string } | null>(null);
  const invalid = validateWebhook(url, events, note, insecureOk);
  const toggle = (e: string) => setEvents((cur) => (cur.includes(e) ? cur.filter((x) => x !== e) : [...cur, e]));

  function close() {
    setUrl(""); setNote(""); setEvents(["stop.ended"]); setError(null); setCreated(null); setBusy(false);
    onClose();
  }

  if (created) {
    return (
      <Dialog open={open} onClose={close} title="Subscription created"
        description={`Racklore will POST signed events to ${created.url}.`}
        footer={<Button variant="primary" onClick={close}>I saved the secret</Button>}>
        <CopyField label="Signing secret" value={created.secret} />
        <Notice tone="accent">This secret is shown only once. Your receiver uses it to check the signature of every request. If you lose it, delete the subscription and create a new one.</Notice>
      </Dialog>
    );
  }

  return (
    <Dialog open={open} dirty={(url !== "" || note !== "") && !busy} onClose={close} title="Subscribe to events"
      description="We send a signed JSON request to your address each time one of these happens. We only send facts we already hold; nothing is written to a plant system.">
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { setError(new Error(invalid)); return; }
        setBusy(true); setError(null);
        try {
          const r = await createWebhook({ url: url.trim(), events, description: note.trim() });
          setCreated({ secret: r.secret, url: r.webhook.url });
          onCreated();
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        <FormField id="webhook-url" label="Address" required hint="Where we send events. Must be https.">
          <Input required maxLength={2000} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://bi.example.com/racklore-hook" autoFocus />
        </FormField>
        <FormField id="webhook-note" label="Note" hint="So you remember what it feeds.">
          <Input maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="BI dashboard" />
        </FormField>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Events</legend>
          <div className="space-y-1">
            {EVENTS.map((ev) => (
              <label key={ev.type} className={cx("flex min-h-10 cursor-pointer items-start gap-2 rounded-md border px-2 py-1.5 text-xs",
                events.includes(ev.type) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="checkbox" className="mt-0.5 accent-accent" checked={events.includes(ev.type)} onChange={() => toggle(ev.type)} />
                <span><span className="font-mono">{ev.type}</span><span className="block text-ink-muted">{ev.description}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid} title={invalid ?? ""}>{busy ? "Creating…" : "Create subscription"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

const HOOK_COLUMNS: Column<Webhook>[] = [
  { id: "url", header: "Address", pinned: true, phone: 1, filter: "text", value: (h) => h.url },
  { id: "events", header: "Events", sortable: false, phone: 3, value: (h) => h.events.join(" "), searchText: (h) => h.events.join(" ") },
  { id: "note", header: "Note", value: (h) => h.description },
  { id: "status", header: "Status", filter: "select", phone: 2, value: (h) => (h.active ? "Active" : "Paused") },
  { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
];

const DELIVERY_COLUMNS: Column<Delivery>[] = [
  { id: "event", header: "Event", pinned: true, phone: 1, filter: "select", value: (d) => d.event_type ?? "" },
  { id: "status", header: "Status", filter: "select", phone: 2, value: (d) => statusLabel(d), sortValue: (d) => d.status },
  { id: "when", header: "Created", value: (d) => d.created_at.slice(0, 16).replace("T", " "), sortValue: (d) => d.created_at },
  { id: "answer", header: "Last answer", value: (d) => (d.last_status ? String(d.last_status) : d.last_error ?? "") },
  { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
];

function Reference() {
  const [ops, setOps] = useState<RefOp[] | null>(null);
  useEffect(() => { import("./v1.openapi.json").then((m) => setOps(operations(m.default as unknown as Spec))); }, []);
  if (!ops) return <p className="px-4 py-3 text-xs text-ink-muted">Loading the reference…</p>;
  return (
    <div className="divide-y divide-line">
      {ops.map((o) => (
        <details key={`${o.method} ${o.path}`} className="px-4 py-2">
          <summary className="flex cursor-pointer flex-wrap items-baseline gap-2 text-sm">
            <span className="w-14 font-mono text-xs font-semibold text-accent">{o.method}</span>
            <span className="font-mono text-xs">{o.path}</span>
            <span className="text-ink-muted">{o.summary}</span>
          </summary>
          <div className="mt-2 space-y-2 pl-16 text-xs text-ink-muted">
            {o.description && <p>{o.description}</p>}
            {o.params.length > 0 && (
              <ul className="space-y-0.5">
                {o.params.map((p) => (
                  <li key={`${p.where}-${p.name}`}><span className="font-mono text-ink">{p.name}</span> <span>({p.where}, {p.type}{p.required ? ", required" : ""})</span>{p.description ? ` ${p.description}` : ""}</li>
                ))}
              </ul>
            )}
            {o.hasBody && <p>Send a JSON body; see the field list in the downloadable reference.</p>}
          </div>
        </details>
      ))}
    </div>
  );
}

export function DevelopersView() {
  const hooks = useLoad(listWebhooks, []);
  const deliveries = useLoad(listDeliveries, []);
  const [creating, setCreating] = useState(false);
  const [removing, setRemoving] = useState<Webhook | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setActionError(null);
    try { await fn(); hooks.reload(); deliveries.reload(); } catch (e) { setActionError(e); } finally { setBusy(false); }
  }

  const hookCols = useMemo<Column<Webhook>[]>(() => {
    const cells: Record<string, Column<Webhook>["cell"]> = {
      url: (h) => <span className={cx("font-mono text-xs", !h.active && "text-ink-muted")}>{h.url}</span>,
      events: (h) => <span className="flex flex-wrap gap-1">{h.events.map((e) => <span key={e} className="rounded bg-surface-sunken px-1.5 py-0.5 font-mono text-xs text-ink-muted">{e}</span>)}</span>,
      status: (h) => (h.active ? <Badge tone="success">Active</Badge> : <Badge tone="neutral">Paused</Badge>),
      actions: (h) => (
        <span className="flex gap-1">
          <Button size="sm" disabled={busy} onClick={() => run(() => setWebhookActive(h.id, !h.active))}>{h.active ? "Pause" : "Resume"}</Button>
          <Button size="sm" variant="danger" onClick={() => setRemoving(h)}>Delete</Button>
        </span>
      ),
    };
    return HOOK_COLUMNS.map((c) => ({ ...c, cell: cells[c.id] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  const deliveryCols = useMemo<Column<Delivery>[]>(() => {
    const cells: Record<string, Column<Delivery>["cell"]> = {
      event: (d) => <span className="font-mono text-xs">{d.event_type}</span>,
      status: (d) => <Badge tone={statusTone(d)}>{statusLabel(d)}</Badge>,
      actions: (d) => <Button size="sm" disabled={busy} onClick={() => run(() => replayDelivery(d.id))}>Replay</Button>,
    };
    return DELIVERY_COLUMNS.map((c) => ({ ...c, cell: cells[c.id] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  const subscribe = <Button variant="primary" onClick={() => setCreating(true)}>Subscribe to events</Button>;
  const rows = deliveries.data ? sortDeliveries(deliveries.data) : null;
  const ex = examples();

  return (
    <div className="space-y-4">
      <Card>
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Build on Racklore</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            A small, stable API (<span className="font-mono">/v1</span>) for your MES, BI tool or integrator: plants, lines, assets, stops, OEE, work orders, alarms, handovers and KPIs. Times are UTC, lists are paged, and v1 only ever gains fields.
          </p>
        </div>
        <ol className="list-decimal space-y-1 px-8 py-3 text-xs text-ink-muted">
          <li>Create a key with <span className="font-mono">plant:read</span> (add <span className="font-mono">plant:write</span> to send assets) on the <Link className="text-accent underline" href="/settings/api-keys">API keys</Link> page.</li>
          <li>Call it with <span className="font-mono">X-API-Key</span>, or use the Python client below.</li>
          <li>Subscribe to events here so you do not have to poll.</li>
        </ol>
      </Card>

      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1 basis-64">
            <h2 className="text-sm font-semibold text-ink">Webhooks</h2>
            <p className="mt-0.5 text-xs text-ink-muted">Signed with HMAC-SHA256, retried with backoff for about 7 hours, logged below and replayable. Owners and admins only.</p>
          </div>
          {hooks.data && hooks.data.length > 0 && subscribe}
        </div>
        <div className="px-4 py-3">
          {actionError != null && <div className="mb-3"><ErrorNotice error={actionError} /></div>}
          <DataTable<Webhook> tableId="webhooks" label="Webhook subscriptions" noun={{ one: "subscription", many: "subscriptions" }} columns={hookCols}
            rows={hooks.data} error={hooks.error} rowId={(h) => h.id} rowTestId="webhook-row" csvName="webhooks" maxHeightClass="max-h-none"
            empty={<EmptyState title="No subscriptions yet" body="Subscribe an address to get a signed request when a stop ends, a shift closes or an alert fires." action={subscribe} />} />
        </div>
      </Card>

      <Card>
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Delivery log</h2>
          <p className="mt-0.5 text-xs text-ink-muted">Every send and every retry. Replay sends the same event again with the same delivery id, so your receiver can ignore repeats.</p>
        </div>
        <div className="px-4 py-3">
          <DataTable<Delivery> tableId="webhook-deliveries" label="Webhook deliveries" noun={{ one: "delivery", many: "deliveries" }} columns={deliveryCols}
            rows={rows} error={deliveries.error} rowId={(d) => d.id} rowTestId="delivery-row" csvName="webhook-deliveries" maxHeightClass="max-h-96"
            empty={<EmptyState title="Nothing sent yet" body="Deliveries appear here after the first event happens." />} />
        </div>
      </Card>

      <Card>
        <div className="border-b border-line px-4 py-3"><h2 className="text-sm font-semibold text-ink">Copy-paste examples</h2></div>
        <div className="space-y-4 px-4 py-3">
          {ex.map((e) => (
            <div key={e.id}>
              <div className="mb-1 flex items-center justify-between gap-2">
                <h3 className="text-xs font-medium text-ink">{e.title}</h3>
                <CopyExample value={e.code} title={e.title} />
              </div>
              <pre tabIndex={0} aria-label={`Code: ${e.title}`} className="overflow-x-auto rounded-md border border-line bg-surface-sunken p-3 font-mono text-xs text-ink"><code>{e.code}</code></pre>
            </div>
          ))}
          <p className="text-xs text-ink-muted">Install the client with <span className="font-mono">pip install ./clients/python</span> (standard library only). Replace the placeholder address with your Racklore API address.</p>
        </div>
      </Card>

      <Card>
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">API reference (v1)</h2>
          <p className="mt-0.5 text-xs text-ink-muted">Rendered from the OpenAPI contract that CI guards against breaking changes. Lists take <span className="font-mono">limit</span> and <span className="font-mono">cursor</span>; times are ISO 8601 UTC.</p>
        </div>
        <Reference />
      </Card>

      <SubscribeDialog open={creating} onClose={() => setCreating(false)} onCreated={() => { hooks.reload(); deliveries.reload(); }} />
      <ConfirmDialog open={!!removing} busy={busy} onClose={() => setRemoving(null)}
        onConfirm={async () => { const h = removing; setRemoving(null); if (h) await run(() => deleteWebhook(h.id)); }}
        title={`Delete the subscription to ${removing?.url ?? ""}?`}
        body="We stop sending events there and its delivery log is removed. This cannot be undone."
        confirmLabel="Delete subscription" />
    </div>
  );
}
