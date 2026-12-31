"use client";
/**
 * /papercuts (brief 264). Everyone sees their own papercuts with the status and any reply (and the replies are marked
 * read once seen). Owners and admins also get the whole company's list in the shared DataTable, where they set a
 * status, write a reply and look at the screenshot. People are never ranked or counted here.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { FormField } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Button, Card, EmptyState } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api";
import { useLoad } from "@/features/plants/use-load";
import { allPapercuts, answerPapercut, loadScreenshot, markRepliesSeen, myPapercuts, PAPERCUTS_CHANGED } from "./api";
import { PAPERCUT_COLUMNS } from "./columns";
import { STATUS_LABEL, STATUSES, statusTone } from "./logic";
import { openPapercut } from "./papercut-state";
import type { Papercut, Status } from "./types";
import { MayRead } from "@/features/access/may-read";

const FIELD = "min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-9 md:text-sm";
const when = (iso: string) => iso.slice(0, 10);

function useRefresh(reload: () => void) {
  const ref = useRef(reload);
  useEffect(() => { ref.current = reload; });
  useEffect(() => {
    const go = () => ref.current();
    window.addEventListener(PAPERCUTS_CHANGED, go);
    return () => window.removeEventListener(PAPERCUTS_CHANGED, go);
  }, []);
}

export function PapercutsView() {
  return (
    <div className="space-y-6">
      <MyPapercuts />
      <MayRead read="/papercuts"><AllPapercuts /></MayRead>
    </div>
  );
}

function MyPapercuts() {
  const { data, error, reload } = useLoad(myPapercuts, []);
  useRefresh(reload);
  const unread = data?.unread_replies ?? 0;
  // Reading the list is what marks replies read; the dot stays until then.
  useEffect(() => { if (unread > 0) { const t = setTimeout(() => { markRepliesSeen().catch(() => { /* best effort */ }); }, 4000); return () => clearTimeout(t); } }, [unread]);
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm font-semibold text-ink">Your papercuts</h2>
          <p className="mt-0.5 text-xs text-ink-muted">Small things that got in your way. Press <kbd className="rounded border border-line px-1 font-mono">Alt</kbd> + <kbd className="rounded border border-line px-1 font-mono">Shift</kbd> + <kbd className="rounded border border-line px-1 font-mono">?</kbd> anywhere to flag one. Only you and your admins see them.</p>
        </div>
        <Button variant="primary" onClick={openPapercut}>Flag a papercut</Button>
      </div>
      <div className="px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <p className="text-sm text-ink-muted">Loading…</p>
          : data.items.length === 0 ? <EmptyState title="Nothing flagged yet" body="When something small keeps getting in your way, one line is enough." />
          : (
            <ul className="divide-y divide-line" data-testid="my-papercuts">
              {data.items.map((p) => (
                <li key={p.id} data-testid="my-papercut" className="py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 flex-1 text-ink">{p.text}</span>
                    <Badge tone={statusTone(p.status)}>{STATUS_LABEL[p.status]}</Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">{p.page} · {when(p.created_at)}</p>
                  {p.reply && <p data-testid="papercut-reply" className="mt-1 rounded-md bg-surface-sunken px-2 py-1 text-xs text-ink">{p.reply_seen ? "" : "New reply: "}{p.reply}</p>}
                </li>
              ))}
            </ul>
          )}
      </div>
    </Card>
  );
}

function AllPapercuts() {
  const [status, setStatus] = useState<Status | "">("");
  const { data, error, reload } = useLoad(() => allPapercuts(status || undefined), [status]);
  useRefresh(reload);
  const [open, setOpen] = useState<Papercut | null>(null);
  const forbidden = error instanceof ApiError && error.status === 403;
  const columns = useMemo<Column<Papercut>[]>(() => {
    const cells: Record<string, Column<Papercut>["cell"]> = {
      text: (p) => <span className="font-medium">{p.text}</span>,
      status: (p) => <Badge tone={statusTone(p.status)}>{STATUS_LABEL[p.status]}</Badge>,
      page: (p) => <span className="font-mono text-xs">{p.page}</span>,
      reply: (p) => (p.reply ? <span className="text-xs">{p.reply}</span> : <span className="text-xs text-ink-muted">No reply</span>),
      actions: (p) => <Button size="sm" onClick={() => setOpen(p)} aria-label={`Answer: ${p.text}`}>Answer</Button>,
    };
    return PAPERCUT_COLUMNS.map((c) => ({ ...c, cell: cells[c.id] }));
  }, []);
  if (forbidden) return null;       // not an admin: their own list above is all there is
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm font-semibold text-ink">All papercuts</h2>
          <p className="mt-0.5 text-xs text-ink-muted">Everything the company flagged, newest first. Owners and admins only. A reply goes to the reporter&apos;s inbox.</p>
        </div>
        <label className="text-xs text-ink-muted">Status{" "}
          <select aria-label="Filter by status" className="ml-1 min-h-9 rounded-md border border-line-strong bg-surface px-2 text-sm text-ink" value={status} onChange={(e) => setStatus(e.target.value as Status | "")}>
            <option value="">All</option>
            {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        </label>
      </div>
      <div className="px-4 py-3">
        <DataTable<Papercut> tableId="papercuts" label="Papercuts" noun={{ one: "papercut", many: "papercuts" }} columns={columns}
          rows={data?.items ?? null} error={error} rowId={(p) => p.id} rowTestId="papercut-row" csvName="papercuts" maxHeightClass="max-h-none"
          empty={<EmptyState title="No papercuts" body="When someone flags one it lands here." />} />
      </div>
      {open && <AnswerDialog cut={open} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); reload(); }} />}
    </Card>
  );
}

function AnswerDialog({ cut, onClose, onSaved }: { cut: Papercut; onClose: () => void; onSaved: () => void }) {
  const [status, setStatus] = useState<Status>(cut.status);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [shot, setShot] = useState<string | null>(null);
  useEffect(() => {
    if (!cut.has_screenshot) return;
    let url: string | null = null, live = true;
    loadScreenshot(cut.id).then((u) => { url = u; if (live) setShot(u); });
    return () => { live = false; if (url?.startsWith("blob:")) URL.revokeObjectURL(url); };
  }, [cut.id, cut.has_screenshot]);
  const changed = status !== cut.status || reply.trim() !== "";
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!changed) return;
    setBusy(true); setError(null);
    try {
      await answerPapercut(cut.id, { ...(status !== cut.status ? { status } : {}), ...(reply.trim() ? { reply: reply.trim() } : {}) });
      onSaved();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }} dirty={changed && !busy} title="Answer a papercut" description={`${cut.role} on ${cut.page}, ${when(cut.created_at)}`}>
      <form className="space-y-4" onSubmit={save} data-testid="papercut-answer">
        <p className="rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink">{cut.text}</p>
        {cut.has_screenshot && (shot
          // eslint-disable-next-line @next/next/no-img-element
          ? <img src={shot} alt="Screenshot the reporter sent" className="max-h-64 w-auto rounded border border-line" />
          : <p className="text-xs text-ink-muted">Loading the picture…</p>)}
        {cut.reply && <p className="text-xs text-ink-muted">Last reply: {cut.reply}</p>}
        <FormField id="papercut-status" label="Status">
          <select className={FIELD} value={status} onChange={(e) => setStatus(e.target.value as Status)}>
            {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        </FormField>
        <FormField id="papercut-reply" label="Reply to the reporter" hint="They see it in their inbox. Say what happens next.">
          <textarea rows={3} maxLength={1000} className={FIELD} value={reply} onChange={(e) => setReply(e.target.value)} />
        </FormField>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !changed}>{busy ? "Saving…" : "Save"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
