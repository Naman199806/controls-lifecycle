"use client";
/** My workspace (brief 121): my drafts, notes and experiments (private, or shared with named people), my projects
 *  (this week's fault or next year's retrofit), what others shared with me, and change requests waiting for my
 *  review. Pick drafts and publish them to a line: a change request with a reason that a steward reviews. */
import Link from "next/link";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createItem, listItems, listProjects, openChangeRequest, reviewQueue } from "./api";
import { KINDS, KIND_LABEL, diffSummary, routingLine, safetyWords, whenLabel } from "./logic";
import { ItemStatusBadge, ViewAs, myName } from "./shared";
import type { ChangeRequest, HubKind, WorkItem } from "./types";

const enc = encodeURIComponent;
type Line = { id: string; name: string };

function NewDraft({ lines, onDone }: { lines: Line[]; onDone: (w: WorkItem) => void }) {
  const [kind, setKind] = useState<HubKind>("troubleshooting");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [line, setLine] = useState(lines[0]?.id ?? "");
  const [err, setErr] = useState<unknown>(null);
  const safety = safetyWords(kind, title, body);
  return (
    <Card aria-label="New draft" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">New draft</h2>
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Kind"><Select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as HubKind)}>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}</Select></Field>
        <Field label="Line"><Select aria-label="Line" value={line} onChange={(e) => setLine(e.target.value)}>
          <option value="">No line yet</option>
          {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
      </div>
      <Field label="Title"><Input aria-label="Title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Capper jam E21" /></Field>
      <Field label="Text"><textarea aria-label="Text" rows={7} value={body} onChange={(e) => setBody(e.target.value)}
        className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
        placeholder={"1. What to check first\n2. ...\n3. How to restart"} /></Field>
      {safety.length > 0 && <p className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">Touches safety ({safety.join(", ")}): publishing it needs the line owner or a safety reviewer.</p>}
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" disabled={!title.trim() || !body.trim()} onClick={async () => {
        setErr(null);
        try { onDone(await createItem({ kind, title: title.trim(), body, line_id: line || null, visibility: "private", shared_with: [] })); setTitle(""); setBody(""); }
        catch (e) { setErr(e); }
      }}>Save draft</Button>
      <p className="text-xs text-ink-faint">Drafts are private to you until you share them with named people or publish them.</p>
    </Card>
  );
}

function Publish({ items, lines, onDone }: { items: WorkItem[]; lines: Line[]; onDone: (cr: ChangeRequest) => void }) {
  const lineId = items[0]?.line_id ?? "";
  const [title, setTitle] = useState(items.length === 1 ? items[0].title : "");
  const [reason, setReason] = useState("");
  const [name, setName] = useState(myName());
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const mixed = items.some((i) => i.line_id !== lineId);
  return (
    <Card aria-label="Publish to line" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Publish {items.length} {items.length === 1 ? "draft" : "drafts"} to {lines.find((l) => l.id === lineId)?.name ?? "a line"}</h2>
      {mixed || !lineId ? <p className="text-sm text-danger">Pick drafts on one line (set the line on each draft first).</p> : null}
      <Field label="Title"><Input aria-label="Change title" value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Reason"><Input aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why line main should change" /></Field>
      <Field label="Your name"><Input aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)} /></Field>
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" disabled={busy || mixed || !lineId || !title.trim() || !reason.trim() || !name.trim()} onClick={async () => {
        setBusy(true); setErr(null);
        try { onDone(await openChangeRequest(lineId, items.map((i) => i.id), title.trim(), reason.trim(), name.trim())); } catch (e) { setErr(e); } finally { setBusy(false); }
      }}>Send for review</Button>
    </Card>
  );
}

function ItemsTable({ items, lines, selected, onToggle }: { items: WorkItem[]; lines: Line[]; selected?: Set<string>; onToggle?: (id: string) => void }) {
  const lineName = (id: string | null) => lines.find((l) => l.id === id)?.name ?? "No line";
  return (
    <ul className="divide-y divide-line">
      {items.map((w) => (
        <li key={w.id} className="flex items-start gap-3 px-4 py-2.5">
          {onToggle && (
            <input type="checkbox" className="mt-1.5 h-4 w-4" aria-label={`Select ${w.title}`} checked={selected?.has(w.id) ?? false}
              disabled={w.status !== "draft"} onChange={() => onToggle(w.id)} />
          )}
          <Link href={`/workspace/items/${enc(w.id)}`} className="min-w-0 flex-1 hover:underline">
            <span className="block text-sm font-medium text-ink">{w.title}</span>
            <span className="block text-xs text-ink-muted">{KIND_LABEL[w.kind]} · {lineName(w.line_id)} · edited {whenLabel(w.updated_at)}</span>
          </Link>
          <span className="flex shrink-0 flex-wrap justify-end gap-1.5">
            <Badge>{w.visibility === "shared" ? `Shared with ${w.shared_with.length}` : "Private"}</Badge>
            <ItemStatusBadge status={w.status} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function Body({ tick, bump, sent, setSent }: { tick: number; bump: () => void; sent: ChangeRequest | null; setSent: (c: ChangeRequest) => void }) {
  const res = useLoad(async () => {
    const plants = await listPlants();
    const lines = (await Promise.all(plants.map((p) => listLines(p.id)))).flat().map((l) => ({ id: l.id, name: l.name }));
    const [items, projects, queue] = await Promise.all([listItems(), listProjects(), reviewQueue()]);
    return { lines, items, projects, queue };
  }, [tick]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading workspace" />;
  const { lines, items, projects, queue } = res.data;
  const mine = items.filter((w) => w.mine);
  const shared = items.filter((w) => !w.mine);
  const picked = mine.filter((w) => selected.has(w.id));
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        {sent && (
          <p role="status" className="rounded-md bg-success-soft px-3 py-2 text-sm text-success">
            Sent for review: {sent.title}. {routingLine(sent)}{" "}
            <Link className="underline" href={`/lines/${enc(sent.line_id)}/hub/changes/${enc(sent.id)}`}>Open the change request</Link>
          </p>
        )}
        <Card aria-label="Waiting for my review">
          <CardHeader title="Waiting for my review" subtitle="Routed to you today, including while you cover for an owner who is away" />
          {queue.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">Nothing waiting for you.</p> : (
            <ul className="divide-y divide-line">
              {queue.map((c) => (
                <li key={c.id}>
                  <Link href={`/lines/${enc(c.line_id)}/hub/changes/${enc(c.id)}`} className="block px-4 py-2.5 hover:bg-surface-sunken">
                    <span className="block text-sm font-medium text-ink">{c.title}</span>
                    <span className="block text-xs text-ink-muted">{c.author_name} · {diffSummary(c.diff_summary)}{c.routing?.covering ? " · you are covering" : ""}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card aria-label="My drafts">
          <CardHeader title="My drafts and notes" subtitle="Tick drafts on one line, then publish them"
            actions={picked.length ? <Badge tone="accent">{picked.length} selected</Badge> : undefined} />
          {mine.length === 0 ? <EmptyState title="No drafts yet" body="Write a troubleshooting guide, SOP or note here, then publish it to the line." /> :
            <ItemsTable items={mine} lines={lines} selected={selected} onToggle={toggle} />}
        </Card>
        <Card aria-label="Shared with me">
          <CardHeader title="Shared with me" subtitle="Others' drafts you can read; they stay theirs" />
          {shared.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">Nothing shared with you.</p> : <ItemsTable items={shared} lines={lines} />}
        </Card>
      </div>
      <div className="space-y-4">
        {picked.length > 0 && <Publish key={[...selected].join()} items={picked} lines={lines} onDone={(c) => { setSent(c); setSelected(new Set()); bump(); }} />}
        <NewDraft lines={lines} onDone={() => bump()} />
        <Card aria-label="Projects">
          <CardHeader title="Projects" />
          {projects.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">No projects.</p> : (
            <ul className="divide-y divide-line">
              {projects.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-sm">
                  <span className="text-ink">{p.title}</span>
                  <span className="flex gap-1.5"><Badge>{p.horizon === "long" ? "Long-term" : "This week"}</Badge><Badge>{p.item_count} items</Badge></span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <ButtonLink href="/workspace/handover" variant="ghost" size="sm">Someone leaving? Hand over their work</ButtonLink>
      </div>
    </div>
  );
}

function Inner() {
  const [tick, setTick] = useState(0);
  const [sent, setSent] = useState<ChangeRequest | null>(null);
  const bump = () => setTick((t) => t + 1);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "My workspace" }]} />
      <PageHeader title="My workspace" description="Your drafts, notes and projects. Publish to a line's main when they are ready: a steward reviews every change."
        actions={<ViewAs onChange={bump} />} />
      <Body key={tick} tick={tick} bump={bump} sent={sent} setSent={setSent} />
    </div>
  );
}

export default function WorkspacePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
