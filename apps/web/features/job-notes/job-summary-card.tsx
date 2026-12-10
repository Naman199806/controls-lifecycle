"use client";
/** Job summary (brief 155): when the stop is resolved, 2 to 4 sentences drafted from its fix log. The tech confirms
 *  in one tap (or edits, then confirms); only a confirmed summary is filed to line main, under the machine and fault
 *  code. A draft is labelled and never filed. Read-only toward the plant. */
import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Skeleton, cx } from "@/components/ui/primitives";
import { useLocale } from "@/lib/i18n/use-locale";
import { confirmJobSummary, draftJobSummary, getJobSummary } from "./api";
import { confirmBody } from "./logic";
import { jt } from "./messages";
import type { JobSummary, JobSummaryView } from "./types";

// The same name the incident quick log keeps in this browser (accounts carry no display name yet).
const NAME_KEY = "incident-author-name";
const NAME_EVENT = "incident-author-name-change";

function subscribeName(cb: () => void) {
  window.addEventListener(NAME_EVENT, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(NAME_EVENT, cb); window.removeEventListener("storage", cb); };
}

function useName(): [string, (v: string) => void] {
  const name = useSyncExternalStore(subscribeName, () => window.localStorage.getItem(NAME_KEY) ?? "", () => "");
  return [name, (v: string) => { window.localStorage.setItem(NAME_KEY, v); window.dispatchEvent(new Event(NAME_EVENT)); }];
}

function Sentences({ s }: { s: JobSummary }) {
  if (s.status === "confirmed") return <p className="text-sm leading-6 text-ink">{s.text}</p>;
  return (
    <ul className="space-y-1 text-sm leading-6 text-ink">
      {s.sentences.map((x, i) => (
        <li key={i}>
          {x.text}
          {x.cites.map((c) => (
            <a key={c} href={`#event-${c}`} title="Jump to the cited entry"
              className="ml-1 rounded bg-surface-sunken px-1 align-middle font-mono text-[11px] text-ink-muted hover:text-ink">log</a>
          ))}
        </li>
      ))}
    </ul>
  );
}

/** ``status`` is the page's view of the stop: the card reloads when it changes (for example on resolve). */
export function JobSummaryCard({ incidentId, status, readOnly = false }: { incidentId: string; status?: string; readOnly?: boolean }) {
  const { locale } = useLocale();
  const [view, setView] = useState<JobSummaryView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useName();
  const closedHint = status === "resolved" || status === "closed";

  useEffect(() => {
    let live = true;
    getJobSummary(incidentId, closedHint).then(
      (v) => { if (live) setView(v); },
      (e: unknown) => { if (live) setError(e); });
    return () => { live = false; };
  }, [incidentId, closedHint]);

  async function draft() {
    setBusy(true); setError(null); setMessage(null);
    try {
      const r = await draftJobSummary(incidentId, locale);
      setMessage(r.message);
      if (r.summary) setView((v) => ({ incident_id: incidentId, stop_closed: v?.stop_closed ?? true, summary: r.summary }));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  async function confirm(s: JobSummary) {
    const body = confirmBody(s, name, editing);
    if (!body) return;
    setBusy(true); setError(null);
    try {
      const done = await confirmJobSummary(s.id, body);
      setEditing(null);
      setView((v) => ({ incident_id: incidentId, stop_closed: v?.stop_closed ?? true, summary: done }));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const s = view?.summary ?? null;
  const draftReady = s != null && s.status === "draft";
  const canConfirm = draftReady && confirmBody(s, name, editing) != null;
  return (
    <Card aria-label={jt(locale, "summary.title")}>
      <CardHeader title={jt(locale, "summary.title")}
        subtitle={s ? <span className={cx(s.status === "confirmed" ? "text-success" : s.origin === "ai" ? "text-info" : "text-ink-muted")}>{s.label}</span>
          : jt(locale, "summary.subtitle")} />
      <div className="space-y-3 px-4 py-3">
        {error != null && <ErrorNotice error={error} />}
        {message && <p className="text-xs text-ink-muted">{message}</p>}
        {view == null && error == null ? (
          <div className="space-y-2" aria-busy="true"><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-2/3" /></div>
        ) : view && !view.stop_closed ? (
          <p className="text-sm text-ink-muted">{jt(locale, "summary.open")}</p>
        ) : !s ? (
          <div className="space-y-3">
            <p className="text-sm text-ink-muted">{jt(locale, "summary.none")}</p>
            {!readOnly && <Button variant="primary" onClick={draft} disabled={busy}>{busy ? jt(locale, "summary.working") : jt(locale, "summary.draft")}</Button>}
          </div>
        ) : s.status === "confirmed" ? (
          <div className="space-y-2">
            <Sentences s={s} />
            <p className="rounded-md border border-success/40 bg-success-soft px-3 py-2 text-sm text-ink">
              {s.filed ? <>{jt(locale, "summary.filed")} · {jt(locale, "summary.confirmedBy", { name: s.confirmed_by_name ?? "" })}
                {s.line_main_href && <> · <Link className="underline" href={s.line_main_href}>{jt(locale, "summary.openMain")}</Link></>}</>
                : jt(locale, "summary.filedNoLine")}
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {editing != null ? (
              <div className="space-y-1">
                <label htmlFor="job-summary-edit" className="text-xs font-medium text-ink">{jt(locale, "summary.editLabel")}</label>
                <textarea id="job-summary-edit" rows={5} value={editing} maxLength={4000} onChange={(e) => setEditing(e.target.value)}
                  className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent" />
              </div>
            ) : <Sentences s={s} />}
            <p className="text-xs text-ink-muted">{jt(locale, "summary.notFiled")}</p>
            {!readOnly && (
              <>
                <Field label={jt(locale, "summary.yourName")} hint={jt(locale, "summary.yourNameHint")}>
                  <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="name" />
                </Field>
                <div className="flex flex-wrap gap-2">
                  <Button variant="primary" onClick={() => confirm(s)} disabled={busy || !canConfirm}>
                    {busy ? jt(locale, "summary.working") : jt(locale, editing != null ? "summary.confirmEdit" : "summary.confirm")}
                  </Button>
                  {editing == null
                    ? <Button onClick={() => setEditing(s.draft_text)} disabled={busy}>{jt(locale, "summary.edit")}</Button>
                    : <Button onClick={() => setEditing(null)} disabled={busy}>{jt(locale, "summary.cancel")}</Button>}
                  {editing == null && <Button variant="ghost" onClick={draft} disabled={busy}>{jt(locale, "summary.redraft")}</Button>}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
