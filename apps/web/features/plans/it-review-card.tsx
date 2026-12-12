"use client";
/** Settings > Plan (brief 116): where the pilot is (proposed -> IT review -> active -> results -> decision) and the
 *  days left, and the IT review: send the security pack link, every question and answer, "no review needed".
 *  The clock comes from rules.pricing.pilot_clock on the API; it starts only when IT approves. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, cx, Field, Input } from "@/components/ui/primitives";
import { CopyField, Dialog, Notice } from "@/features/tenants/settings-ui";
import { answerItQuestion, itReviewNotNeeded, sendItPack, stopItLink } from "./api";
import { clockLine, dateLabel, docLabel, itReviewUrl, PACK_DOCS, reviewBadge, stageSteps, validateEmail } from "./logic";
import type { ItQuestionAdmin, ItReviewAdmin, PilotClock } from "./types";

const field = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none";

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); return true; } catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  return { busy, error, run, setError };
}

/* ---------- The pilot's stage and days left ---------- */
export function PilotStages({ clock }: { clock: PilotClock }) {
  const steps = stageSteps(clock.stage);
  return (
    <div className="space-y-2">
      <ol className="flex flex-wrap items-center gap-1 text-xs" aria-label="Pilot stages">
        {steps.map((s, i) => (
          <li key={s.key} className="flex items-center gap-1" aria-current={s.state === "current" ? "step" : undefined}>
            <span className={cx("inline-flex min-h-7 items-center rounded-full border px-2.5 font-medium",
              s.state === "current" ? "border-accent bg-accent-soft text-accent-strong"
                : s.state === "done" ? "border-line bg-surface-sunken text-ink-muted" : "border-line text-ink-faint")}>
              {s.state === "done" && <span aria-hidden className="mr-1">✓</span>}{s.label}
              {s.state === "done" && <span className="sr-only"> (done)</span>}
            </span>
            {i < steps.length - 1 && <span aria-hidden className="text-ink-faint">›</span>}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <p className="text-sm font-semibold tabular-nums text-ink">{clockLine(clock)}</p>
        <p className="text-xs text-ink-muted">{clock.message}</p>
      </div>
      {clock.clock_started && clock.start && (
        <p className="text-xs text-ink-muted">
          Day 1 {dateLabel(clock.start)} · results report {dateLabel(clock.results_due)} · last day {dateLabel(clock.end)}
          {clock.budget_year_start && <> · a paid plan would start {dateLabel(clock.budget_year_start)}</>}
        </p>
      )}
    </div>
  );
}

/* ---------- Send the pack / no review needed ---------- */
function SendDialog({ planId, onClose, onDone }: { planId: string; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [days, setDays] = useState(14);
  const act = useAction();
  const invalid = validateEmail(email);
  return (
    <Dialog open onClose={onClose} title="Send the security pack to IT"
      description="You get one link to send your IT reviewer. It needs no login and expires. The pilot's clock waits until they approve.">
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        if (await act.run(() => sendItPack(planId, { reviewer_name: name || null, reviewer_email: email || null, expires_in_days: days }))) { onClose(); onDone(); }
      }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Reviewer's name" hint="Optional"><Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" /></Field>
          <Field label="Reviewer's email" hint="Optional. We do not email it; you send the link."><Input type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" /></Field>
        </div>
        <Field label="Link works for" hint="1 to 30 days">
          <Input type="number" min={1} max={30} className="w-24 tabular-nums" value={days} onChange={(e) => setDays(Math.min(30, Math.max(1, Number(e.target.value) || 14)))} />
        </Field>
        {act.error != null && <ErrorNotice error={act.error} />}
        <div className="flex justify-end gap-2 border-t border-line pt-3">
          <Button className="min-h-11 md:min-h-0" onClick={onClose}>Cancel</Button>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !!invalid} title={invalid ?? ""}>{act.busy ? "Making link…" : "Make the link"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function NotNeededDialog({ planId, onClose, onDone }: { planId: string; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState("");
  const act = useAction();
  return (
    <Dialog open onClose={onClose} title="No IT review needed"
      description="Your name is kept with the pilot as the person who said no review is needed. The 30-day clock starts today.">
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        if (await act.run(() => itReviewNotNeeded(planId, { by_name: name }))) { onClose(); onDone(); }
      }}>
        <Field label="Your name"><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></Field>
        {act.error != null && <ErrorNotice error={act.error} />}
        <div className="flex justify-end gap-2 border-t border-line pt-3">
          <Button className="min-h-11 md:min-h-0" onClick={onClose}>Cancel</Button>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !name.trim()}>Start the clock today</Button>
        </div>
      </form>
    </Dialog>
  );
}

/* ---------- One question and its answer ---------- */
function QuestionRow({ q, planId, canAnswer, onChanged }: { q: ItQuestionAdmin; planId: string; canAnswer: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [answer, setAnswer] = useState(q.answer ?? "");
  const [by, setBy] = useState(q.answered_by ?? "");
  const [docs, setDocs] = useState<string[]>(q.doc_links);
  const act = useAction();
  const toggle = (p: string) => setDocs((d) => (d.includes(p) ? d.filter((x) => x !== p) : [...d, p]));
  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 basis-72">
          <p className="text-sm font-medium text-ink">{q.question}</p>
          <p className="text-xs text-ink-muted">{q.asked_by_name}{q.asked_by_email && <> · {q.asked_by_email}</>} · {dateLabel(q.asked_at)}</p>
        </div>
        <Badge tone={q.answer ? "success" : "accent"}>{q.answer ? "Answered" : "Open"}</Badge>
      </div>
      {q.answer && !open && (
        <div className="border-l-2 border-line pl-3 text-sm text-ink">
          <p>{q.answer}</p>
          <p className="mt-1 text-xs text-ink-muted">
            {q.answered_by} · {dateLabel(q.answered_at)}
            {q.doc_links.length > 0 && <> · {q.doc_links.map(docLabel).join(", ")}</>}
          </p>
        </div>
      )}
      {canAnswer && !open && <Button size="sm" className="min-h-11 md:min-h-0" variant={q.answer ? "ghost" : "primary"} onClick={() => setOpen(true)}>{q.answer ? "Edit answer" : "Answer"}</Button>}
      {open && (
        <form className="space-y-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await act.run(() => answerItQuestion(planId, q.id, { answer, answered_by: by || null, doc_links: docs }))) { setOpen(false); onChanged(); }
        }}>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink">Answer</span>
            <textarea required rows={3} maxLength={4000} value={answer} onChange={(e) => setAnswer(e.target.value)} className={field} />
          </label>
          <Field label="Answered by" hint="Your name, as the reviewer sees it"><Input maxLength={120} value={by} onChange={(e) => setBy(e.target.value)} autoComplete="name" /></Field>
          <fieldset>
            <legend className="mb-1 text-xs font-medium text-ink">Point to the pack</legend>
            <div className="flex flex-wrap gap-2">
              {PACK_DOCS.map((d) => (
                <label key={d.path} className={cx("flex min-h-10 cursor-pointer items-center gap-2 rounded-md border px-2.5 text-xs",
                  docs.includes(d.path) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted")}>
                  <input type="checkbox" className="accent-accent" checked={docs.includes(d.path)} onChange={() => toggle(d.path)} />{d.label}
                </label>
              ))}
            </div>
          </fieldset>
          {act.error != null && <ErrorNotice error={act.error} />}
          <div className="flex justify-end gap-2">
            <Button className="min-h-11 md:min-h-0" onClick={() => setOpen(false)}>Cancel</Button>
            <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !answer.trim()}>{act.busy ? "Saving…" : "Save answer"}</Button>
          </div>
        </form>
      )}
    </li>
  );
}

/* ---------- The IT review card ---------- */
export function ItReviewCard({ planId, data, onChanged }: { planId: string; data: ItReviewAdmin; onChanged: () => void }) {
  const [sending, setSending] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const act = useAction();
  const r = data.review;
  const badge = reviewBadge(r?.status);
  const approved = r?.status === "approved";
  const waiting = !data.clock.clock_started && data.clock.stage !== "cancelled";
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-ink">IT review</h2>
            <Badge tone={badge.tone}>{r?.not_needed ? "Not needed" : badge.label}</Badge>
            {data.open_questions > 0 && <Badge tone="accent">{data.open_questions} to answer</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {approved && r
              ? r.not_needed ? <>{r.reviewer_name} said no review is needed on {dateLabel(r.approved_on)}. Day 1 was that day.</>
                : <>Approved by {r.reviewer_name} on {dateLabel(r.approved_on)}. The pilot clock started that day.</>
              : r?.status === "declined" ? <>Declined by {r.reviewer_name}{r.notes && <>: “{r.notes}”</>}. Answer their questions, then send a new link.</>
              : "Send your IT reviewer the security pack before the first call. The 30-day clock waits until they approve."}
          </p>
        </div>
        {!approved && (
          <div className="flex flex-wrap gap-2">
            <Button className="min-h-11 md:min-h-0" variant="primary" onClick={() => setSending(true)}>{r?.pack_sent_at ? "Send a new link" : "Send to IT"}</Button>
            {waiting && <Button className="min-h-11 md:min-h-0" variant="ghost" onClick={() => setSkipping(true)}>No review needed</Button>}
          </div>
        )}
      </div>
      {data.link && (
        <div className="space-y-2 border-b border-line px-4 py-3">
          <CopyField label="Reviewer's link" value={itReviewUrl(origin, data.link)} />
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
            <span>No login needed. Works until {dateLabel(r?.link_expires_at)}{r?.reviewer_email && <> · for {r.reviewer_email}</>}.</span>
            <Button size="sm" className="min-h-11 md:min-h-0" variant="ghost" disabled={act.busy} onClick={() => act.run(() => stopItLink(planId)).then((ok) => ok && onChanged())}>Stop link</Button>
          </div>
        </div>
      )}
      {r && r.pack_sent_at && !data.link && !approved && (
        <div className="border-b border-line px-4 py-3"><Notice tone="accent">The reviewer&apos;s link has expired or was stopped. Send a new link.</Notice></div>
      )}
      {data.questions.length > 0 ? (
        <ul className="divide-y divide-line" aria-label="Questions from IT">
          {data.questions.map((q) => <QuestionRow key={q.id} q={q} planId={planId} canAnswer onChanged={onChanged} />)}
        </ul>
      ) : r && !r.not_needed ? <p className="px-4 py-3 text-sm text-ink-muted">No questions yet. Questions the reviewer asks on the link show here for you to answer.</p> : null}
      {act.error != null && <div className="px-4 pb-3"><ErrorNotice error={act.error} /></div>}
      {sending && <SendDialog planId={planId} onClose={() => setSending(false)} onDone={onChanged} />}
      {skipping && <NotNeededDialog planId={planId} onClose={() => setSkipping(false)} onDone={onChanged} />}
    </Card>
  );
}
