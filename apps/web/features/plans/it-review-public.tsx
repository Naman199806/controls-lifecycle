"use client";
/** The IT reviewer's page (brief 116): /it-review/<token>, no login. The security pack, the read-only proof per source,
 *  a checklist, questions and answers, and "approve with your name" (the pilot's clock starts that day). The signed,
 *  expiring token is the only credential; nothing here can change anything in the plant. */
import { BarePage } from "@/components/shell/bare-page";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, Field, Input } from "@/components/ui/primitives";
import { Notice } from "@/features/tenants/settings-ui";
import { askPublicReview, decidePublicReview, getPublicReview } from "./api";
import { dateLabel, docLabel, reviewBadge, reviewOpen, validateAsk, validateDecision } from "./logic";
import type { ItReviewPublic } from "./types";
import { useLoad } from "@/features/plants/use-load";

const field = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none";

function Brand() {
  return (
    <div className="flex items-center gap-2">
      <span aria-hidden className="grid size-8 place-items-center rounded-md bg-accent font-semibold text-accent-ink">R</span>
      <span className="text-sm font-semibold tracking-tight text-ink">Racklore</span>
      <span className="text-sm text-ink-muted">· Security review</span>
    </div>
  );
}

function Pack({ v }: { v: ItReviewPublic }) {
  return (
    <Card>
      <CardHeader title="The security pack" subtitle="Each section points at the document that backs it. If a statement and the code disagree, the code wins: tell the plant." />
      <div className="grid gap-px bg-line md:grid-cols-2">
        {v.pack.map((s) => (
          <section key={s.key} aria-labelledby={`pack-${s.key}`} className="bg-surface px-4 py-3">
            <h3 id={`pack-${s.key}`} className="text-sm font-semibold text-ink">{s.title}</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-ink-muted">{s.points.map((p) => <li key={p}>{p}</li>)}</ul>
            <p className="mt-2 font-mono text-xs text-ink-faint">{s.doc}</p>
          </section>
        ))}
      </div>
    </Card>
  );
}

function Permissions({ v }: { v: ItReviewPublic }) {
  return (
    <Card>
      <CardHeader title="Read-only proof: what we ask for, source by source" subtitle="Racklore never writes to a PLC, robot, HMI, MES or CMMS. Each connector is built so it cannot." />
      <ul className="divide-y divide-line">
        {v.permissions.map((p) => (
          <li key={p.source} className="grid gap-2 px-4 py-3 md:grid-cols-[12rem_1fr_1fr]">
            <p className="text-sm font-semibold text-ink">{p.source}</p>
            <div>
              <p className="text-xs font-medium text-ink-muted">We ask for</p>
              <p className="text-sm text-ink">{p.we_ask_for}</p>
            </div>
            <div>
              <p className="text-xs font-medium text-ink-muted">What we never do</p>
              <ul className="list-disc pl-5 text-sm text-ink">{p.we_never.map((n) => <li key={n}>{n}</li>)}</ul>
              <p className="mt-1 break-all font-mono text-xs text-ink-faint">{p.proof}</p>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Questions({ v, token, onChange }: { v: ItReviewPublic; token: string; onChange: (v: ItReviewPublic) => void }) {
  const [q, setQ] = useState("");
  const [name, setName] = useState(v.reviewer_name ?? "");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invalid = validateAsk(q, name, email);
  return (
    <Card>
      <CardHeader title="Questions and answers" subtitle="Every question and answer is kept, and the plant's admin sees them all." />
      {v.questions.length > 0 ? (
        <ul className="divide-y divide-line">
          {v.questions.map((x) => (
            <li key={x.id} className="space-y-1 px-4 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="min-w-0 flex-1 basis-64 text-sm font-medium text-ink">{x.question}</p>
                <Badge tone={x.answer ? "success" : "accent"}>{x.answer ? "Answered" : "Waiting for the plant"}</Badge>
              </div>
              <p className="text-xs text-ink-muted">{x.asked_by_name} · {dateLabel(x.asked_at)}</p>
              {x.answer && (
                <div className="mt-1 border-l-2 border-line pl-3 text-sm text-ink">
                  <p>{x.answer}</p>
                  <p className="mt-1 text-xs text-ink-muted">{x.answered_by} · {dateLabel(x.answered_at)}
                    {x.doc_links.length > 0 && <> · see {x.doc_links.map(docLabel).join(", ")}</>}</p>
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : <p className="px-4 py-3 text-sm text-ink-muted">No questions yet.</p>}
      {reviewOpen(v) && (
        <form className="space-y-3 border-t border-line px-4 py-3" onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true); setError(null);
          try { onChange(await askPublicReview(token, { question: q, name, email: email || null })); setQ(""); }
          catch (err) { setError(err); } finally { setBusy(false); }
        }}>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink">Your question</span>
            <textarea rows={3} maxLength={2000} value={q} onChange={(e) => setQ(e.target.value)} className={field} placeholder="Which ports does the collector open?" />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Your name"><Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></Field>
            <Field label="Your email" hint="Optional, only the plant sees it"><Input type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></Field>
          </div>
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end"><Button type="submit" disabled={busy || !!invalid} title={invalid ?? ""}>{busy ? "Sending…" : "Ask the plant"}</Button></div>
        </form>
      )}
    </Card>
  );
}

function Decision({ v, token, onChange }: { v: ItReviewPublic; token: string; onChange: (v: ItReviewPublic) => void }) {
  const [ticked, setTicked] = useState<string[]>([]);
  const [name, setName] = useState(v.reviewer_name ?? "");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const all = v.checklist.map((c) => c.key);
  const toggle = (k: string) => setTicked((t) => (t.includes(k) ? t.filter((x) => x !== k) : [...t, k]));
  async function decide(decision: "approved" | "declined") {
    const err = validateDecision(decision, name, notes, ticked, all);
    if (err) { setError(new Error(err)); return; }
    setBusy(true); setError(null);
    try { onChange(await decidePublicReview(token, { decision, name, notes: notes || null, checklist: ticked })); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  if (!reviewOpen(v)) {
    return (
      <Notice tone={v.status === "approved" ? "success" : "accent"}>
        {v.status === "approved" ? `Approved by ${v.reviewer_name}. The plant's ${v.pilot_days}-day pilot clock has started. Thank you.`
          : `Declined by ${v.reviewer_name}. The plant will answer and may send you a new link.`}
      </Notice>
    );
  }
  const approveBlocked = validateDecision("approved", name, notes, ticked, all);
  return (
    <Card>
      <CardHeader title="Your decision" subtitle={v.clock_message} />
      <fieldset className="px-4 py-3">
        <legend className="mb-1 text-xs font-medium text-ink">Checklist ({ticked.length} of {all.length})</legend>
        <ul className="grid gap-2">
          {v.checklist.map((c) => (
            <li key={c.key}>
              <label className={cx("flex min-h-10 cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm",
                ticked.includes(c.key) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink")}>
                <input type="checkbox" className="accent-accent" checked={ticked.includes(c.key)} onChange={() => toggle(c.key)} />{c.label}
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <div className="space-y-3 border-t border-line px-4 py-3">
        <Field label="Your name" hint="Kept with the pilot as the person who approved or declined"><Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" className="sm:w-80" /></Field>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-ink">Note</span>
          <textarea rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} className={field} placeholder="Required if you decline" />
        </label>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" disabled={busy} onClick={() => decide("declined")}>Decline</Button>
          <Button variant="primary" disabled={busy || !!approveBlocked} title={approveBlocked ?? ""} onClick={() => decide("approved")}>Approve and start the pilot</Button>
        </div>
      </div>
    </Card>
  );
}

export function ItReviewPage({ token }: { token: string }) {
  const load = useLoad(() => getPublicReview(token), [token]);
  const [latest, setLatest] = useState<ItReviewPublic | null>(null);
  const v = latest ?? load.data;
  const badge = reviewBadge(v?.status);
  return (
    <main data-bare-page className="mx-auto w-full max-w-5xl space-y-4 px-4 py-6"><BarePage />
      <Brand />
      {load.error != null && !v ? (
        <Card className="px-4 py-4">
          <h1 className="text-xl font-semibold text-ink">This review link does not work</h1>
          <p className="mt-1 text-sm text-ink-muted">It may have expired or been replaced by a newer link. Ask the plant to send the security pack again.</p>
          <div className="mt-3"><ErrorNotice error={load.error} /></div>
        </Card>
      ) : !v ? (
        <div role="status" aria-label="Loading the review" className="h-40 rounded-lg bg-surface-sunken" />
      ) : (
        <>
          <header className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight text-ink">IT review for {v.plant_name}{v.line_name && ` · ${v.line_name}`}</h1>
              <Badge tone={badge.tone}>{badge.label}</Badge>
            </div>
            <p className="text-sm text-ink-muted">
              The plant wants to run a free {v.pilot_days}-day pilot of Racklore on one line. Their pilot clock starts only when you approve.
              {v.link_expires_at && <> This link works until {dateLabel(v.link_expires_at)}.</>}
            </p>
          </header>
          <Pack v={v} />
          <Permissions v={v} />
          <Questions key={`q-${v.questions.length}`} v={v} token={token} onChange={setLatest} />
          <Decision v={v} token={token} onChange={setLatest} />
          <p className="text-xs text-ink-muted">
            More: <a className="font-medium text-accent-strong underline-offset-2 hover:underline" href={v.security_page} target="_blank" rel="noreferrer">security and continuity</a>.
            Nothing on this page can change anything in the plant.
          </p>
        </>
      )}
    </main>
  );
}
