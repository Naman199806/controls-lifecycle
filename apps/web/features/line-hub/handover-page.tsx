"use client";
/** Handover wizard (brief 121): when someone leaves the company, an owner or admin lists everything they own on the
 *  company's lines (drafts, projects, open change requests, stewardships) and moves it to a chosen person. Nothing
 *  is deleted and a record is kept. Removing the member stays blocked until this is done or explicitly skipped
 *  with a reason. */
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { handOver, listPeople, ownedBy, skipHandover } from "./api";
import { groupOwned, handoverSummary } from "./logic";
import { ViewAs } from "./shared";
import type { Handover, Person } from "./types";

function Steps({ people }: { people: Person[] }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<Handover | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const owned = useLoad(() => (from ? ownedBy(from) : Promise.resolve(null)), [from, done?.id]);
  const name = (id: string) => people.find((p) => p.user_id === id)?.name ?? id;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        <Card className="space-y-2 px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">1. Who is leaving?</h2>
          <Select aria-label="Who is leaving" value={from} onChange={(e) => { setFrom(e.target.value); setDone(null); setErr(null); }}>
            <option value="">Choose a person…</option>
            {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name} ({p.role})</option>)}
          </Select>
        </Card>
        {from && (
          <Card aria-label="What they own">
            <CardHeader title={`2. What ${name(from)} owns`} subtitle="Drafts by title only; their content moves unread"
              actions={owned.data ? <Badge tone={owned.data.handover_required ? "danger" : "success"}>{owned.data.handover_required ? "Handover needed before removal" : "Nothing blocks removal"}</Badge> : undefined} />
            {owned.error != null ? <ErrorNotice error={owned.error} className="mx-4 mb-3" /> : !owned.data ? <SkeletonRows rows={3} /> :
              owned.data.items.length === 0 ? <EmptyState title="Nothing to hand over" body="This person owns no drafts, change requests or stewardships." /> : (
                <div className="divide-y divide-line">
                  {groupOwned(owned.data.items).map((g) => (
                    <section key={g.kind} aria-label={g.label} className="px-4 py-2.5">
                      <h3 className="text-xs uppercase tracking-wide text-ink-muted">{g.label} ({g.items.length})</h3>
                      <ul className="mt-1 space-y-0.5 text-sm text-ink">{g.items.map((o) => <li key={o.id}>{o.kind === "stewardship" ? `${o.title} of a line` : o.title}</li>)}</ul>
                    </section>
                  ))}
                </div>
              )}
          </Card>
        )}
      </div>
      {from && (
        <div className="space-y-4">
          <Card className="space-y-2 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">3. Move it to</h2>
            <Select aria-label="Move it to" value={to} onChange={(e) => setTo(e.target.value)}>
              <option value="">Choose a person…</option>
              {people.filter((p) => p.user_id !== from).map((p) => <option key={p.user_id} value={p.user_id}>{p.name} ({p.role})</option>)}
            </Select>
            <Button variant="primary" disabled={!to} onClick={async () => {
              setErr(null);
              try { setDone(await handOver(from, to, name(to))); } catch (e) { setErr(e); }
            }}>Hand over everything</Button>
            {done && !done.skipped && <p role="status" className="rounded-md bg-success-soft px-3 py-2 text-sm text-success">{handoverSummary(done.items_moved)} {name(from)} can now be removed.</p>}
          </Card>
          <Card className="space-y-2 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Or skip the handover</h2>
            <p className="text-xs text-ink-muted">Only when nothing they own is worth keeping. The reason is recorded.</p>
            <Field label="Reason"><Input aria-label="Reason to skip" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <Button variant="danger" disabled={!reason.trim()} onClick={async () => {
              setErr(null);
              try { setDone(await skipHandover(from, reason.trim())); } catch (e) { setErr(e); }
            }}>Skip with this reason</Button>
            {done?.skipped && <p role="status" className="text-sm text-ink">Skipped and recorded. {name(from)} can now be removed.</p>}
          </Card>
          {err != null && <ErrorNotice error={err} />}
        </div>
      )}
    </div>
  );
}

function Inner() {
  const [tick, setTick] = useState(0);
  const res = useLoad(() => listPeople(), [tick]);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "My workspace", href: "/workspace" }, { label: "Handover" }]} />
      <PageHeader title="Hand over line work" description="Someone is leaving: move their drafts, projects, open change requests and stewardships to a colleague so nothing is lost or orphaned."
        actions={<ViewAs onChange={() => setTick((t) => t + 1)} />} />
      {res.error != null ? <ErrorNotice error={res.error} /> : !res.data ? <SkeletonRows rows={4} /> : <Steps key={tick} people={res.data} />}
    </div>
  );
}

export default function HandoverPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
