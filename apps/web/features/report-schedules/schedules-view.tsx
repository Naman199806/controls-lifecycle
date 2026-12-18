"use client";
/** /reports/schedules: subscribe to the report packs, preview them as you would get them, pause or unsubscribe, see what was sent. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { deleteDefault, getPreview, getSchedules, listDefaults, listSends, openPreviewPdf, retrySend, setDefault, setSubscriptionStatus, subscribe } from "./api";
import { DefaultsPanel } from "./defaults-panel";
import { CHANNEL_SHORT, SUB_LABEL } from "./logic";
import { PackView } from "./pack-view";
import { SendsTable } from "./sends-table";
import { SubscribeForm } from "./subscribe-form";
import type { NewSubscription, PackKey, Schedules, Subscription } from "./types";

function Subscriptions({ data, onChange }: { data: Schedules; onChange: () => void }) {
  const [err, setErr] = useState<unknown>(null);
  const title = (k: string) => data.packs.find((p) => p.key === k)?.title ?? k;
  const act = async (s: Subscription, status: Subscription["status"]) => {
    setErr(null);
    try { await setSubscriptionStatus(s.id, status); onChange(); } catch (x) { setErr(x); }
  };
  if (!data.subscriptions.length) return <EmptyState title="You are not subscribed to any report" body="Pick one below. It arrives on the day and time you choose." />;
  return (
    <div>
      {err != null && <ErrorNotice error={err} />}
      <ul className="divide-y divide-line" data-testid="subscriptions">
        {data.subscriptions.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-3 px-4 py-3" data-testid="subscription" data-pack={s.pack_key} data-status={s.status}>
            <div className="min-w-56 flex-1">
              <div className="text-sm font-medium text-ink">{title(s.pack_key)} <span className="font-normal text-ink-muted">by {CHANNEL_SHORT[s.channel].toLowerCase()}</span></div>
              <div className="text-xs text-ink-muted">{s.next_text}{s.source === "default" ? " · set by your plant admin" : ""}</div>
            </div>
            <Badge tone={s.status === "active" ? "success" : "neutral"}>{SUB_LABEL[s.status]}</Badge>
            <div className="flex gap-2">
              {s.status === "active"
                ? <Button size="sm" onClick={() => void act(s, "paused")} aria-label={`Pause ${title(s.pack_key)}`}>Pause</Button>
                : <Button size="sm" onClick={() => void act(s, "active")} aria-label={`${s.status === "paused" ? "Resume" : "Subscribe again to"} ${title(s.pack_key)}`}>{s.status === "paused" ? "Resume" : "Subscribe again"}</Button>}
              {s.status !== "unsubscribed" && <Button size="sm" onClick={() => void act(s, "unsubscribed")} aria-label={`Unsubscribe from ${title(s.pack_key)}`}>Unsubscribe</Button>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Preview({ pack }: { pack: PackKey }) {
  const doc = useLoad(() => getPreview(pack), [pack]);
  const [err, setErr] = useState<unknown>(null);
  if (doc.error != null) return <ErrorNotice error={doc.error} />;
  if (!doc.data) return <SkeletonRows rows={4} label="Building the preview" />;
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-ink-muted">This is what you would get today, built from what you can open.</p>
        <Button size="sm" onClick={() => { setErr(null); openPreviewPdf(pack).catch(setErr); }}>Open as PDF</Button>
      </div>
      {err != null && <ErrorNotice error={err} />}
      <PackView pack={doc.data} />
    </div>
  );
}

export function SchedulesView() {
  const data = useLoad(getSchedules, []);
  const sends = useLoad(() => listSends(false), []);
  const [everyone, setEveryone] = useState(false);
  const all = useLoad(() => (everyone ? listSends(true) : Promise.resolve(null)), [everyone]);
  const defaults = useLoad(() => (data.data?.is_admin ? listDefaults() : Promise.resolve(null)), [data.data?.is_admin]);
  const [previewing, setPreviewing] = useState<PackKey | null>(null);
  const [pack, setPack] = useState<string | undefined>();
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={6} label="Loading report schedules" />;
  const d = data.data;
  const save = async (body: NewSubscription) => { await subscribe(body); setPreviewing(body.pack_key); data.reload(); sends.reload(); };
  const retry = async (id: string) => { await retrySend(id); sends.reload(); all.reload(); };
  const shownSends = everyone ? all.data : sends.data;
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Your subscriptions" subtitle="Every message has a link to pause or unsubscribe, no sign-in needed." />
        <Subscriptions data={d} onChange={() => data.reload()} />
      </Card>
      <Card>
        <CardHeader title="Subscribe to a report" subtitle="Each report is built for you: only the lines and people you can open." />
        <div className="grid gap-6 p-4 lg:grid-cols-[minmax(0,24rem)_1fr]">
          <div className="space-y-3">
            <SubscribeForm packs={d.packs} channels={d.channels} tz={d.tz} pack={pack} onPack={(k) => { setPack(k); setPreviewing(k as PackKey); }} onSave={save} />
            <ul className="space-y-1 text-xs text-ink-muted">
              {d.packs.filter((p) => !p.allowed).map((p) => <li key={p.key}><span className="font-medium text-ink">{p.title}:</span> {p.why}</li>)}
            </ul>
          </div>
          <div data-testid="preview">
            {previewing ? <Preview pack={previewing} /> : (
              <div className="rounded-lg border border-dashed border-line p-6 text-center text-sm text-ink-muted">
                Choose a report to see what it would hold today.
                <div className="mt-3 flex flex-wrap justify-center gap-2">
                  {d.packs.filter((p) => p.allowed).map((p) => <Button key={p.key} size="sm" onClick={() => setPreviewing(p.key)}>Preview {p.title}</Button>)}
                </div>
              </div>
            )}
          </div>
        </div>
      </Card>
      <Card>
        <CardHeader title="What was sent" subtitle="Delivered means the channel accepted it. A failed send shows why and can be retried."
          actions={d.is_admin ? <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={everyone} onChange={(e) => setEveryone(e.target.checked)} />Everyone</label> : undefined} />
        <div className="p-3" data-testid="send-log">
          <SendsTable sends={shownSends ?? null} packs={d.packs} everyone={everyone} onRetry={retry} />
        </div>
      </Card>
      {d.is_admin && (
        <Card>
          <CardHeader title="Default subscriptions per role" subtitle="Plant admins only." />
          <div className="p-4">
            <DefaultsPanel packs={d.packs} channels={d.channels} tz={d.tz} roles={d.departments} defaults={defaults.data}
              onSave={async (body, role) => { await setDefault({ ...body, role_key: role }); defaults.reload(); }}
              onRemove={async (id) => { await deleteDefault(id); defaults.reload(); }} />
          </div>
        </Card>
      )}
    </div>
  );
}
