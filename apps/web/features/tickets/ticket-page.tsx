"use client";
/**
 * One ticket (brief 195), on desktop and phone: header with number, title, status, kind, priority and the line › machine
 * trail; the timeline (description, then comments and events in time order); files; and the side panel. A comment can be
 * edited (shows "edited"); after 15 minutes it can only be struck through, so the record stays honest.
 */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type ClipboardEvent } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, EmptyState, Field, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { CloseWithFix } from "@/features/fault-history/close-with-fix";
import { LastTimePanel } from "@/features/fault-history/last-time-panel";
import { formatDowntime } from "@/features/work-orders/logic";
import { AttachmentView, FilePicker, pastedFiles, toAttachment } from "./attachments";
import { Avatar, KindBadge, PriorityBadge, RichText, StatusBadge } from "./bits";
import {
  CLOSE_LABEL, commentRights, isClosed, isComment, isOverdue, STATUS_LABEL, TicketError, WAIT_LABEL, whenText, type Change,
} from "./logic";
import { MentionPicker } from "@/features/ticket-views/mention-picker";
import { RoutingPanel } from "@/features/teams/routing-panel";
import { SidePanel } from "./side-panel";
import { useUndo } from "@/features/undo";
import { loadTicket, removeFileServer, SERVER_MODE } from "./server-store";
import { ME, useNotices, useNowMs, usePeople, usePlaces, useTickets, useToday } from "./store";
import { CLOSE_REASONS, STATUSES, WAIT_REASONS, type Activity, type Attachment, type CloseReason, type Ticket, type TicketStatus, type WaitReason } from "./types";

export function TicketPage({ id }: { id: string }) {
  const { ready, tickets, act, editComment, removeComment, error } = useTickets();
  // Signed in: the list has no timeline, so open this ticket's own record now and again while it is on screen.
  useEffect(() => {
    if (!SERVER_MODE) return;
    void loadTicket(id);
    const timer = window.setInterval(() => { if (!document.hidden) void loadTicket(id); }, 20_000);
    return () => window.clearInterval(timer);
  }, [id]);
  const { markRead } = useNotices();
  const people = usePeople();
  const places = usePlaces();
  const today = useToday();
  const nowMs = useNowMs();
  const t = tickets.find((x) => x.id === id || x.number === id || x.number === `#${id}`);

  const ctx = useMemo(() => ({ people, machines: (places.data ?? []).map((p) => ({ id: p.machine_id, name: p.machine })) }), [people, places.data]);
  const numberToId = (n: string) => tickets.find((x) => x.number === n)?.id ?? null;

  if (!ready) return <Loading label="Loading ticket…" />;
  if (!t) {
    return <EmptyState title="That ticket is not here" body={SERVER_MODE ? "It may be restricted to its owner and assignees, or it is not in this plant." : "It may be restricted to its owner and assignees, or it was made in another browser (tickets are kept per browser until the API stores them)."}
      action={<ButtonLink href="/tickets" variant="primary">Back to tickets</ButtonLink>} />;
  }
  const canEdit = true; // everyone in the plant can comment and follow; edits to fields are recorded with who and when.
  const apply = (c: Change): string | null => {
    const r = act([t.id], c);
    return r.skipped[0]?.message ?? null;
  };
  const unread = () => markRead(t.id);

  return (
    <div className="mx-auto max-w-6xl space-y-4" onFocusCapture={unread}>
      {error && <p role="alert" className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">{error}</p>}
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, ...(t.line_id ? [{ label: t.line_name ?? "Line", href: `/lines/${encodeURIComponent(t.line_id)}` }] : []),
        ...(t.machine_id ? [{ label: t.machine_name ?? "Machine", href: `/machines/${encodeURIComponent(t.machine_id)}` }] : []), { label: t.number }]} />
      <header className={`andon ${isOverdue(t, today) ? "andon-stop" : t.status === "waiting" ? "andon-warn" : t.status === "done" || t.status === "verified" ? "andon-run" : ""} space-y-2 rounded-md border border-line bg-surface py-3 pl-5 pr-4`}>
        <h1 className="text-xl font-semibold leading-snug text-ink [overflow-wrap:anywhere] sm:text-2xl">
          <span className="text-ink-muted">{t.number}</span>
          {t.machine_name ? <span className="text-ink-muted"> · {t.machine_name}</span> : null} · {t.title}
        </h1>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge t={t} /><KindBadge k={t.kind} /><PriorityBadge p={t.priority} />
          {isOverdue(t, today) && <Badge tone="danger">Overdue</Badge>}
          {t.restricted && <Badge>Restricted</Badge>}
          {t.status === "done" && t.close_reason && <Badge tone="success">Closed: {CLOSE_LABEL[t.close_reason]}</Badge>}
        </div>
        <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-muted">
          <span className="inline-flex items-center gap-1.5"><Avatar person={t.owner} />Owner {t.owner.name}</span>
          <span className="inline-flex items-center gap-1.5">{t.assignees.length ? <>{t.assignees.map((a) => <Avatar key={a.id} person={a} role="Assignee" />)}Assigned to {t.assignees.map((a) => a.name).join(", ")}</> : "No assignee yet"}</span>
          {t.source.kind !== "manual" && (
            <span>From {t.source.href ? <Link data-testid="source-link" className="text-accent-strong hover:underline" href={t.source.href}>{t.source.label}</Link> : t.source.label}</span>
          )}
        </p>
        <StatusControl t={t} all={tickets} apply={apply} />
      </header>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <main className="min-w-0 space-y-4">
          {t.machine_id && <LastTimePanel ticketId={t.id} machineId={t.machine_id} faultCode={t.fault_code} />}
          {t.status === "done" && t.close_reason === "fixed" && t.machine_id && (
            <CloseWithFix ticket={{ id: t.id, number: t.number, title: t.title, machineId: t.machine_id, faultCode: t.fault_code, alarmText: null }} />
          )}
          <Card>
            <CardHeader title="Timeline" subtitle="The description, then comments and changes in time order." />
            <ol aria-label="Timeline" className="divide-y divide-line">
              <li className="space-y-2 px-4 py-3" data-testid="description">
                <p className="text-xs text-ink-muted">{t.created_by.name} opened this · {whenText(t.created_at)}</p>
                {t.description ? <RichText text={t.description} ctx={ctx} numberToId={numberToId} />
                  : <p className="text-sm text-ink-muted">No description.</p>}
                {(t.fault_code || t.stop_minutes != null || t.cause) && (
                  <dl className="grid gap-2 rounded-md bg-surface-sunken px-3 py-2 text-sm sm:grid-cols-3" aria-label="Carried from the problem">
                    {t.fault_code && <div><dt className="text-xs text-ink-muted">Fault code</dt><dd className="font-mono">{t.fault_code}</dd></div>}
                    {t.stop_minutes != null && <div><dt className="text-xs text-ink-muted">Stop length</dt><dd>{formatDowntime(t.stop_minutes)}</dd></div>}
                    {t.cause && <div className="sm:col-span-3"><dt className="text-xs text-ink-muted">Cause (cited)</dt><dd>{t.cause}{t.cause_source && <span className="text-ink-muted"> · source: {t.cause_source}</span>}</dd></div>}
                  </dl>
                )}
              </li>
              {t.activity.map((a) => (
                <EntryView key={a.id} a={a} t={t} ctx={ctx} numberToId={numberToId} nowMs={nowMs}
                  onEdit={(text) => editComment(t.id, a.id, text)} onRemove={() => removeComment(t.id, a.id)} />
              ))}
            </ol>
          </Card>
          <Composer apply={apply} tickets={tickets} />
        </main>
        <div className="space-y-4">
          <RoutingPanel t={t} />
          <SidePanel t={t} all={tickets} apply={apply} canEdit={canEdit} />
        </div>
      </div>
    </div>
  );
}

/** Change status. Waiting asks what for. Done closes the ticket as "fixed"; "Close as" picks another reason (a duplicate names its original). */
function StatusControl({ t, all, apply }: { t: Ticket; all: Ticket[]; apply: (c: Change) => string | null }) {
  const [wanting, setWanting] = useState(false);
  const [wait, setWait] = useState<WaitReason | "">("");
  const [closeAs, setCloseAs] = useState<CloseReason | "">("");
  const [dup, setDup] = useState("");
  const [error, setError] = useState("");
  const undoable = useUndo();
  const run = (c: Change) => {
    const before: Change = { kind: "status", to: t.status, wait_reason: t.status === "waiting" ? t.wait_reason ?? null : undefined };
    const msg = apply(c);
    setError(msg ?? "");
    // Closing acts at once; Undo puts the ticket back to the status it had.
    if (!msg && c.kind === "status" && c.to === "done" && t.status !== "done") undoable(`Closed ${t.number}.`, async () => { const m = apply(before); if (m) throw new Error(m); });
    // Reopening acts at once too; Undo closes it again, as it was.
    else if (!msg && c.kind === "status" && isClosed(t) && c.to !== "done" && c.to !== "verified") undoable(`Reopened ${t.number}.`, async () => { const m = apply(before); if (m) throw new Error(m); });
    return !msg;
  };
  const reset = () => { setWanting(false); setWait(""); setCloseAs(""); setDup(""); };
  return (
    <div className="space-y-2" aria-label="Change status" role="group">
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Status">
          <Select aria-label="Status" value={wanting ? "waiting" : t.status} className="w-44" onChange={(e) => {
            const v = e.target.value as TicketStatus;
            if (v === "waiting") { setWanting(true); return; }
            reset();
            if (v !== t.status) run({ kind: "status", to: v });
          }}>
            {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </Select>
        </Field>
        {wanting && (
          <>
            <Field label="Waiting for">
              <Select aria-label="Waiting for" value={wait} className="w-40" onChange={(e) => setWait(e.target.value as WaitReason | "")}>
                <option value="">Pick one</option>
                {WAIT_REASONS.map((r) => <option key={r} value={r}>{WAIT_LABEL[r]}</option>)}
              </Select>
            </Field>
            <Button variant="primary" disabled={!wait} onClick={() => { if (run({ kind: "status", to: "waiting", wait_reason: wait || null })) reset(); }}>Apply: Waiting</Button>
            <Button variant="ghost" onClick={reset}>Cancel</Button>
          </>
        )}
        {t.status === "done" && <Button onClick={() => run({ kind: "status", to: "verified" })}>Mark verified</Button>}
        {!isClosed(t) && (
          <Field label="Close as">
            <Select aria-label="Close as" value={closeAs} className="w-44" onChange={(e) => {
              const v = e.target.value as CloseReason | "";
              setCloseAs(v);
              if (v && v !== "duplicate") { if (run({ kind: "status", to: "done", close_reason: v })) reset(); }
            }}>
              <option value="">Close as…</option>
              {CLOSE_REASONS.map((r) => <option key={r} value={r}>{CLOSE_LABEL[r]}</option>)}
            </Select>
          </Field>
        )}
        {closeAs === "duplicate" && !isClosed(t) && (
          <>
            <Field label="Duplicate of">
              <Select aria-label="Duplicate of" value={dup} className="w-64" onChange={(e) => setDup(e.target.value)}>
                <option value="">Pick a ticket</option>
                {all.filter((x) => x.id !== t.id).map((x) => <option key={x.id} value={x.id}>{x.number} {x.title.slice(0, 40)}</option>)}
              </Select>
            </Field>
            <Button variant="primary" disabled={!dup} onClick={() => { if (run({ kind: "status", to: "done", close_reason: "duplicate", duplicate_of: dup })) reset(); }}>Close as duplicate</Button>
          </>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {isClosed(t) && t.close_reason === "duplicate" && t.duplicate_of && (
        <p className="text-sm text-ink-muted">Duplicate of <Link className="text-accent-strong hover:underline" href={`/tickets/${encodeURIComponent(t.duplicate_of)}`}>{all.find((x) => x.id === t.duplicate_of)?.number ?? "another ticket"}</Link></p>
      )}
    </div>
  );
}

function EntryView({ a, t, ctx, numberToId, nowMs, onEdit, onRemove }: {
  a: Activity; t: Ticket; ctx: Parameters<typeof RichText>[0]["ctx"]; numberToId: (n: string) => string | null; nowMs: number;
  onEdit: (text: string) => void; onRemove: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(a.note ?? "");
  const [error, setError] = useState("");
  const files = (a.attachment_ids ?? []).map((id) => t.attachments.find((x) => x.id === id)).filter((x): x is Attachment => !!x);

  if (!isComment(a)) {
    return (
      <li className="flex flex-wrap items-center gap-x-2 px-4 py-2 text-sm text-ink-muted" data-testid="event">
        <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-line-strong" />
        <span className="text-ink">{a.text}</span>
        {a.note && <span>· {a.note}</span>}
        <span className="text-xs">{a.by.name} · {whenText(a.at)}</span>
        {files.length > 0 && <span className="basis-full pl-3.5"><span className="flex flex-wrap gap-2">{files.map((f) => <AttachmentView key={f.id} a={f} onRemove={f.remote && f.by.name === ME.name ? () => void removeFileServer(t.id, f.id, ME) : undefined} />)}</span></span>}
      </li>
    );
  }
  const rights = nowMs ? commentRights(a, ME, new Date(nowMs)) : { edit: false, remove: null };
  const struck = !!a.struck_at;
  return (
    <li className="space-y-2 px-4 py-3" data-testid="comment">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
        <Avatar person={a.by} /><span className="font-medium text-ink">{a.by.name}</span>
        <span>{whenText(a.at)}</span>
        {a.edited_at && <span data-testid="edited">edited</span>}
        {struck && <span data-testid="struck-note">removed by {a.by.name} {whenText(a.struck_at!)}; kept in the record</span>}
        <span className="ml-auto flex gap-1">
          {rights.edit && !editing && <Button size="sm" variant="ghost" onClick={() => { setText(a.note ?? ""); setEditing(true); }}>Edit</Button>}
          {rights.remove && !editing && (
            <Button size="sm" variant="ghost" onClick={onRemove}>{rights.remove === "delete" ? "Delete" : "Strike through"}</Button>
          )}
        </span>
      </div>
      {editing ? (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); try { onEdit(text); setEditing(false); setError(""); } catch (x) { setError(x instanceof TicketError ? x.message : "Could not save."); } }}>
          <textarea aria-label="Edit comment" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={4000}
            className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" />
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <div className="flex gap-2"><Button type="submit" variant="primary" disabled={!text.trim()}>Save</Button><Button type="button" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button></div>
        </form>
      ) : (
        <div className={cx(struck && "line-through opacity-70")}>
          <RichText text={a.note ?? ""} ctx={ctx} numberToId={numberToId} />
        </div>
      )}
      {files.length > 0 && <div className="flex flex-wrap gap-2">{files.map((f) => <AttachmentView key={f.id} a={f} onRemove={f.remote && f.by.name === ME.name ? () => void removeFileServer(t.id, f.id, ME) : undefined} />)}</div>}
    </li>
  );
}

function Composer({ apply, tickets }: { apply: (c: Change) => string | null; tickets: Ticket[] }) {
  const [text, setText] = useState("");
  const [pending, setPending] = useState<Attachment[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const people = usePeople();

  // Files are read before they can be posted. A click on Comment while they are still being read waits for them,
  // so a quick "attach, type, Comment" never posts the words without the files.
  const pendingRef = useRef<Attachment[]>([]);
  const reading = useRef<Promise<void> | null>(null);
  const setPendingNow = (next: Attachment[]) => { pendingRef.current = next; setPending(next); };
  const addFiles = (files: File[]) => {
    setBusy(true); setError("");
    const job = (async () => {
      const at = new Date().toISOString();
      const made: Attachment[] = [];
      const errors: string[] = [];
      for (const f of files.slice(0, 10)) {
        const r = await toAttachment(f, ME, at);
        if (r.attachment) made.push(r.attachment); else if (r.error) errors.push(r.error);
      }
      setPendingNow([...pendingRef.current, ...made]);
      setError(errors.join(" "));
      setBusy(false);
    })();
    reading.current = job.finally(() => { if (reading.current === job) reading.current = null; });
    return reading.current;
  };
  const submit = async () => {
    if (reading.current) await reading.current;
    const files = pendingRef.current;
    if (!text.trim() && files.length === 0) return;
    const msg = apply({ kind: "comment", text, attachments: files, people });
    if (msg) { setError(msg); return; }
    setText(""); setPendingNow([]); setError("");
  };
  const onPaste = (e: ClipboardEvent) => {
    const files = pastedFiles(e);
    if (files.length) { e.preventDefault(); void addFiles(files); }
  };
  const mention = (name: string) => {
    const el = area.current;
    const at = el?.selectionStart ?? text.length;
    setText(`${text.slice(0, at)}${at && !/\s$/.test(text.slice(0, at)) ? " " : ""}@${name} ${text.slice(at)}`);
    el?.focus();
  };

  return (
    <Card>
      <form aria-label="Add a comment" className="space-y-3 p-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <Field label="Comment" hint="Plain text. **bold**, lines starting with - make a list, @Name mentions someone, #1042 links a ticket.">
          <textarea ref={area} value={text} rows={4} maxLength={4000} aria-label="Comment" onChange={(e) => setText(e.target.value)} onPaste={onPaste}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void submit(); } }}
            placeholder="What did you see or do?"
            className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
        </Field>
        {pending.length > 0 && (
          <div className="flex flex-wrap gap-2" aria-label="Files to attach">
            {pending.map((a) => <AttachmentView key={a.id} a={a} onRemove={() => setPendingNow(pendingRef.current.filter((x) => x.id !== a.id))} />)}
          </div>
        )}
        <FilePicker onFiles={(f) => void addFiles(f)} />
        <div className="flex flex-wrap items-center gap-2">
          <MentionPicker people={people} tickets={tickets} onPick={mention} />
          <span className="text-xs text-ink-muted">Press Ctrl+Enter to send.</span>
          <Button type="submit" variant="primary" className="ml-auto" disabled={busy || (!text.trim() && pending.length === 0)}>Comment</Button>
        </div>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <p className="text-xs text-ink-muted">Everyone following gets an in-app update. Email and Teams are a preview: nothing is sent from the demo.</p>
      </form>
    </Card>
  );
}
