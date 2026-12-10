"use client";
/** Admin › Design partners (brief 135): the founder's letters of intent by status, days since sent, a follow-up after
 *  7 days in "sent", and the count for the deck. Racklore never sends the email: it prepares the text and the PDF. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import {
  createLoi, downloadLoi, getLoiEmail, getLoiOptions, getLoiSummary, listLois, markLoi, markLoiSigned, newLoiLink,
  saveLoiNotes, sendLoi, stopLoiLink, updateLoi,
} from "./api";
import {
  STATUS_LABEL, STATUS_TONE, actionsFor, criterionText, dateLabel, draftFrom, emptyDraft, groupByStatus, sinceLabel, usd,
} from "./logic";
import { LoiForm } from "./loi-form";
import type { Loi, LoiEmail, LoiOptions, LoiSummary } from "./types";

const TEXTAREA = "block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40";

function todayPlus(days: number): string {
  const d = new Date(Date.now() + days * 86_400_000);
  return d.toISOString().slice(0, 10);
}

function Summary({ s }: { s: LoiSummary }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Stat label="For the deck" value={s.deck_line} hint="Signed letters of intent" />
      <Stat label="Sent, waiting" value={s.counts.sent} hint={`Days since sent shown per letter`} />
      <Stat label="Follow up" value={s.reminders.length} tone={s.reminders.length ? "accent" : undefined}
        hint={`In "sent" for ${s.remind_after_days} days or more`} />
      <Stat label="Drafts" value={s.counts.draft} hint={`${s.counts.declined} declined · ${s.counts.expired} expired`} />
    </div>
  );
}

function Reminders({ s, selected, onOpen }: { s: LoiSummary; selected: string | null; onOpen: (id: string) => void }) {
  if (!s.reminders.length) return null;
  return (
    <Card>
      <CardHeader title="Follow up" subtitle={`Sent ${s.remind_after_days} or more days ago and not signed yet. Racklore does not send reminders; write to them yourself.`} />
      <ul className="divide-y divide-line">
        {s.reminders.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <span className="min-w-0 text-sm text-ink">
              <span className="font-medium">{r.contact_name}</span> at {r.plant_name}
              <span className="text-ink-muted"> · sent {r.days_since_sent} days ago</span>
            </span>
            <Button size="sm" onClick={() => onOpen(r.id)} disabled={r.id === selected}>{r.id === selected ? "Open below" : "Open letter"}</Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function LoiList({ items, selected, onOpen }: { items: Loi[]; selected: string | null; onOpen: (id: string) => void }) {
  const groups = groupByStatus(items);
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <Card key={g.status}>
          <CardHeader title={<span className="flex items-center gap-2">{STATUS_LABEL[g.status]} <Badge>{g.items.length}</Badge></span>} />
          <div className="hidden md:block">
            <Table>
              <thead><tr><Th>Plant and line</Th><Th>Contact</Th><Th>Status</Th><Th>Since sent</Th><Th>Pilot start</Th><Th><span className="sr-only">Open</span></Th></tr></thead>
              <tbody>
                {g.items.map((l) => (
                  <tr key={l.id} className={l.id === selected ? "bg-accent-soft/40" : undefined}>
                    <Td><div className="font-medium text-ink">{l.plant_name}</div><div className="text-xs text-ink-muted">{l.line_name}</div></Td>
                    <Td><div>{l.contact_name}</div><div className="text-xs text-ink-muted">{l.contact_title ?? l.contact_email}</div></Td>
                    <Td><Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge></Td>
                    <Td className={l.needs_reminder ? "font-medium text-accent-strong" : "text-ink-muted"}>{sinceLabel(l)}</Td>
                    <Td className="tabular-nums text-ink-muted">{dateLabel(l.pilot_start)}</Td>
                    <Td className="text-right"><Button size="sm" onClick={() => onOpen(l.id)} disabled={l.id === selected} aria-label={l.id === selected ? `Letter for ${l.plant_name} is open` : `Open letter for ${l.plant_name}`}>{l.id === selected ? "Opened" : "Open"}</Button></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <ul className="divide-y divide-line md:hidden">
            {g.items.map((l) => (
              <li key={l.id}>
                <button type="button" onClick={() => onOpen(l.id)} disabled={l.id === selected} aria-current={l.id === selected ? "true" : undefined}
                  className="flex min-h-[56px] w-full items-start justify-between gap-3 px-4 py-3 text-left focus-visible:outline-2 focus-visible:outline-accent">
                  <span className="min-w-0">
                    <span className="block font-medium text-ink">{l.plant_name}</span>
                    <span className="block text-xs text-ink-muted">{l.line_name} · {l.contact_name}</span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end gap-1">
                    <Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>
                    <span className={l.needs_reminder ? "text-xs font-medium text-accent-strong" : "text-xs text-ink-muted"}>{sinceLabel(l)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}

function EmailBox({ email }: { email: LoiEmail }) {
  const [copied, setCopied] = useState<string | null>(null);
  async function copy(what: string, text: string) {
    try { await navigator.clipboard.writeText(text); setCopied(what); setTimeout(() => setCopied(null), 1500); } catch { /* clipboard blocked */ }
  }
  return (
    <div className="space-y-2 rounded-md border border-line bg-surface-sunken p-3">
      <p className="text-xs text-ink-muted">Racklore does not send this. Copy it into your own email and attach the PDF ({email.attachment}).</p>
      <div className="text-sm"><span className="text-ink-muted">To:</span> {email.to}</div>
      <div className="text-sm"><span className="text-ink-muted">Subject:</span> {email.subject}</div>
      <label className="block">
        <span className="sr-only">Email text</span>
        <textarea readOnly className={TEXTAREA} rows={9} value={email.body} />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" onClick={() => void copy("body", email.body)}>{copied === "body" ? "Copied" : "Copy email text"}</Button>
        <Button size="sm" onClick={() => void copy("link", email.link)}>{copied === "link" ? "Copied" : "Copy plant link"}</Button>
      </div>
    </div>
  );
}

function Detail({ loi, options, onChanged, onEdit }: { loi: Loi; options: LoiOptions; onChanged: (l: Loi) => void; onEdit: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [email, setEmail] = useState<LoiEmail | null>(null);
  const [notes, setNotes] = useState(loi.notes ?? "");
  const [signing, setSigning] = useState(false);
  const [ref, setRef] = useState("");
  const [signedOn, setSignedOn] = useState(todayPlus(0));
  const acts = actionsFor(loi.status);

  async function run(fn: () => Promise<Loi | void>) {
    setBusy(true);
    setError(null);
    try { const l = await fn(); if (l) onChanged(l); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title={loi.plant_name} subtitle={`${loi.line_name} · ${loi.contact_name}${loi.contact_title ? `, ${loi.contact_title}` : ""}`}
        actions={<Badge tone={STATUS_TONE[loi.status]}>{STATUS_LABEL[loi.status]}</Badge>} />
      <div className="space-y-4 px-4 py-3">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          <dt className="text-ink-muted">Email</dt><dd className="min-w-0 break-words">{loi.contact_email}</dd>
          <dt className="text-ink-muted">Pilot</dt><dd>Free, {loi.pilot_days} days from {dateLabel(loi.pilot_start)}</dd>
          <dt className="text-ink-muted">After the pilot</dt><dd>{usd(loi.price_after_pilot)} a year, no obligation</dd>
          <dt className="text-ink-muted">Since sent</dt><dd className={loi.needs_reminder ? "font-medium text-accent-strong" : undefined}>{sinceLabel(loi)}</dd>
          {loi.status === "signed" && <><dt className="text-ink-muted">Signed</dt><dd className="min-w-0 break-words">{dateLabel(loi.signed_on)} · {loi.signed_file_ref}</dd></>}
        </dl>
        <div>
          <h3 className="mb-1 text-xs font-medium text-ink">Success criteria</h3>
          {loi.success_criteria.length
            ? <ul className="list-disc space-y-0.5 pl-5 text-sm text-ink">{loi.success_criteria.map((c) => <li key={c.key}>{criterionText(c, options)}</li>)}</ul>
            : <p className="text-sm text-ink-muted">None yet: the letter says you will agree them before the pilot starts.</p>}
        </div>

        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => void run(async () => { await downloadLoi(loi.id, "pdf"); })} disabled={busy}>Download PDF</Button>
          <Button size="sm" onClick={() => void run(async () => { await downloadLoi(loi.id, "docx"); })} disabled={busy}>Download Word file</Button>
          {acts.includes("edit") && <Button size="sm" onClick={onEdit} disabled={busy}>Edit draft</Button>}
          {acts.includes("send") && <Button size="sm" variant="primary" disabled={busy}
            onClick={() => void run(async () => { const r = await sendLoi(loi.id); setEmail(r.email); return r.loi; })}>Mark sent and prepare email</Button>}
          {acts.includes("email") && <Button size="sm" disabled={busy || !loi.link}
            onClick={() => void run(async () => { setEmail(await getLoiEmail(loi)); })}>Show email text</Button>}
          {acts.includes("signed") && <Button size="sm" variant="primary" disabled={busy} onClick={() => setSigning(true)}>Record signed letter</Button>}
          {acts.includes("expired") && <Button size="sm" disabled={busy} onClick={() => void run(() => markLoi(loi.id, "expired"))}>Mark expired</Button>}
          {acts.includes("declined") && <Button size="sm" variant="danger" disabled={busy} onClick={() => void run(() => markLoi(loi.id, "declined"))}>Mark declined</Button>}
        </div>

        {signing && (
          <form className="grid grid-cols-1 items-end gap-3 rounded-md border border-line p-3 sm:grid-cols-[1fr_auto_auto]"
            onSubmit={(e) => { e.preventDefault(); if (ref.trim()) void run(async () => { const l = await markLoiSigned(loi.id, ref.trim(), signedOn); setSigning(false); return l; }); }}>
            <Field label="Where the signed copy is kept" hint="For example, a drive path or document ID">
              <Input value={ref} onChange={(e) => setRef(e.target.value)} maxLength={500} />
            </Field>
            <Field label="Signed on"><Input type="date" value={signedOn} onChange={(e) => setSignedOn(e.target.value)} /></Field>
            <Button type="submit" variant="primary" disabled={busy || !ref.trim()}>Save</Button>
          </form>
        )}

        {email && <EmailBox email={email} />}

        {acts.includes("link") && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-ink-muted">Plant link:</span>
            <span>{loi.link ? `works until ${dateLabel(loi.link_expires_at)}` : "stopped"}</span>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => newLoiLink(loi.id))}>Make a new link</Button>
            {loi.link && <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => stopLoiLink(loi.id))}>Stop link</Button>}
          </div>
        )}

        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void run(() => saveLoiNotes(loi.id, notes.trim() || null)); }}>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink">Notes (only you see these)</span>
            <textarea className={TEXTAREA} rows={2} value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <Button size="sm" type="submit" disabled={busy || notes === (loi.notes ?? "")}>Save notes</Button>
        </form>
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}

export function LoiPanel() {
  const opts = useLoad(getLoiOptions, []);
  const list = useLoad(listLois, []);
  const sum = useLoad(getLoiSummary, []);
  const [selected, setSelected] = useState<string | null>(null);
  const [mode, setMode] = useState<"none" | "new" | "edit">("none");
  const [local, setLocal] = useState<Record<string, Loi>>({});
  const items = (list.data ?? []).map((l) => local[l.id] ?? l);
  const extra = Object.values(local).filter((l) => !(list.data ?? []).some((x) => x.id === l.id));
  const all = [...items, ...extra];
  const current = all.find((l) => l.id === selected) ?? null;
  const error = opts.error ?? list.error ?? sum.error;

  function changed(l: Loi) {
    setLocal((m) => ({ ...m, [l.id]: l }));
    setSelected(l.id);
    sum.reload();
  }

  function open(id: string) {
    setSelected(id);
    setMode("none");
    if (typeof window !== "undefined") document.getElementById("loi-detail")?.scrollIntoView({ block: "start" });
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <PageHeader eyebrow="Admin · platform admins only" title="Design partners"
        description="Prepare a one-page, non-binding letter of intent after a good call, and see which are signed. Racklore never sends email: copy the prepared text and attach the PDF yourself."
        actions={<Button variant="primary" onClick={() => { setMode("new"); setSelected(null); }} disabled={!opts.data}>New letter of intent</Button>} />
      {!API_CONFIGURED && <p className="text-xs text-ink-faint">Sample data: fictional plants. Connect the app to the API to work with real letters.</p>}
      {error != null && <ErrorNotice error={error} />}

      {sum.data ? <Summary s={sum.data} /> : !sum.error && <div className="h-20 animate-pulse rounded-lg bg-surface-sunken" aria-hidden />}
      {sum.data && <Reminders s={sum.data} selected={selected} onOpen={open} />}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <div className="min-w-0">
          {!list.data && !list.error && <SkeletonRows rows={5} label="Loading letters of intent" />}
          {list.data && all.length === 0 && mode === "none" && (
            <EmptyState title="No letters of intent yet" body="After a good call with a plant, prepare a one-page, non-binding LOI for a free pilot on one line."
              action={<Button variant="primary" onClick={() => setMode("new")} disabled={!opts.data}>New letter of intent</Button>} />
          )}
          {all.length > 0 && <LoiList items={all} selected={selected} onOpen={open} />}
        </div>
        <div id="loi-detail" className="min-w-0 scroll-mt-4 space-y-4">
          {opts.data && mode === "new" && (
            <LoiForm options={opts.data} initial={emptyDraft(opts.data, todayPlus(14))} title="New letter of intent" submitLabel="Save draft"
              onCancel={() => setMode("none")} onSubmit={async (body) => { const l = await createLoi(body); setMode("none"); changed(l); }} />
          )}
          {opts.data && mode === "edit" && current && (
            <LoiForm key={current.id} options={opts.data} initial={draftFrom(current)} title="Edit draft" submitLabel="Save changes"
              onCancel={() => setMode("none")} onSubmit={async (body) => { const l = await updateLoi(current.id, body); setMode("none"); changed(l); }} />
          )}
          {opts.data && mode === "none" && current && (
            <Detail key={`${current.id}-${current.status}`} loi={current} options={opts.data} onChanged={changed} onEdit={() => setMode("edit")} />
          )}
          {mode === "none" && !current && all.length > 0 && (
            <div className="hidden rounded-lg border border-dashed border-line-strong px-4 py-8 text-center text-sm text-ink-muted xl:block">
              Open a letter to download it, prepare the email or record the signed copy.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
