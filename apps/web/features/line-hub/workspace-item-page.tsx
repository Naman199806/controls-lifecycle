"use client";
/** My workspace › one draft (brief 121): edit the text, share it with named people or keep it private. A draft that
 *  is in review is read-only until a steward decides; editing a published draft starts its next revision. */
import { useParams } from "next/navigation";
import Link from "next/link";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Field, Input, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getItem, listPeople, shareItem, updateItem } from "./api";
import { KIND_LABEL, whenLabel } from "./logic";
import { Body, ItemStatusBadge, ViewAs } from "./shared";
import type { Person, WorkItem } from "./types";

const enc = encodeURIComponent;

function Sharing({ item, people, onSaved }: { item: WorkItem; people: Person[]; onSaved: (w: WorkItem) => void }) {
  const [names, setNames] = useState<string[]>(item.shared_with);
  const [err, setErr] = useState<unknown>(null);
  const others = people.filter((p) => p.user_id !== item.owner_id);
  return (
    <Card aria-label="Sharing" className="space-y-2 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Sharing</h2>
      <p className="text-xs text-ink-muted">Private drafts are visible only to you. People you name can read this draft; it stays yours.</p>
      <fieldset className="space-y-1">
        <legend className="sr-only">Share with</legend>
        {others.map((p) => (
          <label key={p.user_id} className="flex min-h-[40px] items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={names.includes(p.user_id)}
              onChange={(e) => setNames((n) => (e.target.checked ? [...n, p.user_id] : n.filter((x) => x !== p.user_id)))} />
            {p.name} <span className="text-xs text-ink-muted">({p.role})</span>
          </label>
        ))}
      </fieldset>
      {err != null && <ErrorNotice error={err} />}
      <div className="flex gap-2">
        <Button size="sm" variant="primary" disabled={!names.length} onClick={async () => { try { onSaved(await shareItem(item.id, "shared", names)); } catch (e) { setErr(e); } }}>Share with these people</Button>
        <Button size="sm" onClick={async () => { try { onSaved(await shareItem(item.id, "private", [])); setNames([]); } catch (e) { setErr(e); } }}>Make private</Button>
      </div>
    </Card>
  );
}

function Editor({ item, onSaved }: { item: WorkItem; onSaved: (w: WorkItem) => void }) {
  const [title, setTitle] = useState(item.title);
  const [body, setBody] = useState(item.body ?? "");
  const [err, setErr] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const locked = item.status === "in_review";
  return (
    <Card className="space-y-3 px-4 py-3">
      {locked && <p className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">In review: a steward is reading this version. Edit it after they decide.</p>}
      <Field label="Title"><Input aria-label="Title" value={title} disabled={locked} onChange={(e) => { setTitle(e.target.value); setSaved(false); }} /></Field>
      <Field label="Text"><textarea aria-label="Text" rows={12} value={body} disabled={locked} onChange={(e) => { setBody(e.target.value); setSaved(false); }}
        className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-60" /></Field>
      {err != null && <ErrorNotice error={err} />}
      <div className="flex items-center gap-3">
        <Button variant="primary" disabled={locked} onClick={async () => { setErr(null); try { onSaved(await updateItem(item.id, { title, body })); setSaved(true); } catch (e) { setErr(e); } }}>Save draft</Button>
        {saved && <span role="status" className="text-sm text-success">Saved</span>}
      </div>
    </Card>
  );
}

function ItemBody({ id, tick }: { id: string; tick: number }) {
  const res = useLoad(async () => ({ item: await getItem(id), people: await listPeople() }), [id, tick]);
  const [cur, setCur] = useState<WorkItem | null>(null);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading draft" />;
  const item = cur ?? res.data.item;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>Draft</Badge><Badge>{KIND_LABEL[item.kind]}</Badge><ItemStatusBadge status={item.status} />
          {item.source !== "workspace" && <Badge tone="info">Moved in from {item.source.replace("_", " ")}</Badge>}
        </div>
        {item.mine ? <Editor item={item} onSaved={setCur} /> : (
          <Card className="px-4 py-3"><h2 className="mb-2 text-lg font-semibold text-ink">{item.title}</h2><Body text={item.body} />
            <p className="mt-3 text-xs text-ink-muted">Shared with you. It stays the author&apos;s draft; it is not line main.</p></Card>
        )}
      </div>
      <div className="space-y-4">
        <Card className="space-y-1 px-4 py-3 text-sm">
          <p className="text-ink-muted">Last edited {whenLabel(item.updated_at)}</p>
          {item.open_change_request_id && item.line_id && (
            <Link className="text-accent-strong underline" href={`/lines/${enc(item.line_id)}/hub/changes/${enc(item.open_change_request_id)}`}>Open its change request</Link>
          )}
          {item.library_item_id && item.line_id && (
            <p><Link className="text-accent-strong underline" href={`/lines/${enc(item.line_id)}/hub/${enc(item.library_item_id)}`}>See it in line main</Link></p>
          )}
          {item.line_id && <p><Link className="underline" href={`/lines/${enc(item.line_id)}/hub`}>Line main of this line</Link></p>}
        </Card>
        {item.mine && <Sharing item={item} people={res.data.people} onSaved={setCur} />}
      </div>
    </div>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const [tick, setTick] = useState(0);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "My workspace", href: "/workspace" }, { label: "Draft" }]} />
      <PageHeader title="Draft" description="Only you edit your drafts. Publish them from your workspace." actions={<ViewAs onChange={() => setTick((t) => t + 1)} />} />
      <ItemBody key={tick} id={id} tick={tick} />
    </div>
  );
}

export default function WorkspaceItemPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
