"use client";
/** One work order: act on it (assign, status, due date, note); every change shows who and when. */
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { isOverdue, PRIORITY_LABEL, STATUS_LABEL, whenText } from "./orders-logic";
import { useOrders, usePeople, useToday } from "./orders-store";
import { PRIORITIES, STATUSES, UNASSIGNED, type OrderStatus, type Priority } from "./orders-types";
import { PRIORITY_TONE, ReadOnlyNote, STATUS_TONE } from "./orders-view";
import { formatDowntime } from "./logic";

export function OrderDetail({ id }: { id: string }) {
  const { ready, orders, act } = useOrders();
  const people = usePeople();
  const [note, setNote] = useState("");
  const today = useToday();
  const o = orders.find((x) => x.id === id);
  if (!ready) return <Loading label="Loading work order…" />;
  if (!o) {
    return <EmptyState title="That work order is not here" body="It may have been made in another browser. Orders are kept per browser until the API stores them."
      action={<ButtonLink href="/work-orders" variant="primary">Back to work orders</ButtonLink>} />;
  }
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <Breadcrumbs items={[{ label: "Work orders", href: "/work-orders" }, { label: o.number }]} />
      <PageHeader title={`${o.number} · ${o.title}`}
        description={<span className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS_TONE[o.status]}>{STATUS_LABEL[o.status]}</Badge>
          <Badge tone={PRIORITY_TONE[o.priority]}>{PRIORITY_LABEL[o.priority]}</Badge>
          {isOverdue(o, today) && <Badge tone="danger">Overdue</Badge>}
        </span>} />
      <ReadOnlyNote />

      <Card>
        <CardHeader title="Where it came from" />
        <dl className="grid gap-3 px-4 py-3 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-ink-muted">Machine</dt><dd>
            {o.machine_id ? <Link className="text-accent-strong hover:underline" href={`/machines/${encodeURIComponent(o.machine_id)}`}>{o.machine_name ?? o.machine_id}</Link> : "—"}
            {o.line_name && <span className="text-ink-muted"> · {o.line_name}</span>}</dd></div>
          <div><dt className="text-xs text-ink-muted">Created from</dt><dd>
            {o.source.href ? <Link data-testid="source-link" className="text-accent-strong hover:underline" href={o.source.href}>{o.source.label}</Link> : o.source.label}</dd></div>
          {o.fault_code && <div><dt className="text-xs text-ink-muted">Fault code</dt><dd className="font-mono">{o.fault_code}</dd></div>}
          {o.stop_minutes != null && <div><dt className="text-xs text-ink-muted">Stop length</dt><dd>{formatDowntime(o.stop_minutes)}</dd></div>}
          {o.cause && <div className="sm:col-span-2"><dt className="text-xs text-ink-muted">Cause (cited)</dt><dd>{o.cause}{o.cause_source && <span className="text-ink-muted"> · source: {o.cause_source}</span>}</dd></div>}
          <div><dt className="text-xs text-ink-muted">Created</dt><dd>{whenText(o.created_at)} · {o.created_by.name}</dd></div>
        </dl>
      </Card>

      <Card>
        <CardHeader title="Act on it" />
        <div className="grid gap-3 px-4 py-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Assignee">
            <Select value={o.assignee?.id ?? UNASSIGNED} onChange={(e) => act([o.id], { kind: "assign", to: people.find((p) => p.id === e.target.value) ?? null })}>
              <option value={UNASSIGNED}>Unassigned</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          <Field label="Status">
            <Select value={o.status} onChange={(e) => act([o.id], { kind: "status", to: e.target.value as OrderStatus })}>
              {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
            </Select>
          </Field>
          <Field label="Priority">
            <Select value={o.priority} onChange={(e) => act([o.id], { kind: "priority", to: e.target.value as Priority })}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
            </Select>
          </Field>
          <Field label="Due date">
            <Input type="date" value={o.due_on ?? ""} onChange={(e) => act([o.id], { kind: "due", to: e.target.value || null })} />
          </Field>
        </div>
        <form className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3"
          onSubmit={(e) => { e.preventDefault(); if (note.trim()) { act([o.id], { kind: "note", text: note }); setNote(""); } }}>
          <div className="min-w-60 flex-1"><Field label="Add a note"><Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="What did you find or do?" /></Field></div>
          <Button type="submit" disabled={!note.trim()}>Add note</Button>
        </form>
      </Card>

      <Card>
        <CardHeader title="History" subtitle="Who changed what, and when." />
        <ol className="divide-y divide-line" aria-label="History">
          {[...o.activity].reverse().map((a) => (
            <li key={a.id} className="px-4 py-2.5 text-sm" data-testid="history-entry">
              <p className="text-ink">{a.text}{a.note && <>: <span>{a.note}</span></>}</p>
              <p className="text-xs text-ink-muted">{a.by.name} · {whenText(a.at)}</p>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
