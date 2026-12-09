"use client";
/** CitedAnswer (brief 120): an AI answer shown only after every citation was checked against the plant's files by
 *  fixed rules, each check visible and one tap from its source, "verify before acting" on anything that changes the
 *  machine, and big right / wrong / partly buttons. AI proposes and cites; the rules check; a person decides. */
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Skeleton, cx } from "@/components/ui/primitives";
import { checkAnswer, sendFeedback } from "@/features/accuracy/api";
import { useLoad } from "@/features/plants/use-load";
import {
  CHECKING, CHECK_FAILED, MAX_WHAT_WRONG, OPEN_LABEL, STATUS_LABEL, STATUS_TONE, VERDICT_LABEL, asksWhatWrong,
  feedbackProblem, openHref, orderedResults, summaryTone, thanksLine, wrongBeforeLine,
} from "./logic";
import type { AnswerCheck, AnswerFeature, CheckResult, FeedbackOut, RawCitation, Verdict } from "./types";

export interface CitedAnswerProps {
  feature: AnswerFeature;
  machineId: string | null;
  question: string;
  answerText: string;
  citations: RawCitation[];
  /** The answer itself, rendered by the feature. Shown once the checks are back. */
  children: ReactNode;
  /** Injected in tests and the design gallery; default: the API (or the offline mock). */
  check?: typeof checkAnswer;
  send?: typeof sendFeedback;
}

const BANNER: Record<"success" | "danger" | "neutral", string> = {
  success: "border-success bg-success-soft text-success",
  danger: "border-danger bg-danger-soft text-danger",
  neutral: "border-line bg-surface-sunken text-ink-muted",
};

function CheckRow({ r, machineId }: { r: CheckResult; machineId: string | null }) {
  const href = openHref(r, machineId);
  return (
    <li className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS_TONE[r.status]}>
            <span aria-hidden className="mr-1">{r.status === "verified" ? "✓" : r.status === "not_verified" ? "!" : "–"}</span>
            {STATUS_LABEL[r.status]}
          </Badge>
          <span className={cx("text-sm font-medium text-ink", r.kind === "rung" || r.kind === "part" ? "font-mono" : "")}>{r.label}</span>
        </div>
        <p className={cx("text-sm", r.status === "not_verified" ? "text-danger" : "text-ink-muted")}>{r.message}</p>
        <p className="text-xs text-ink-faint">Rule {r.rule}</p>
      </div>
      {href && (
        <Link href={href} className="inline-flex h-10 shrink-0 items-center justify-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:border-accent focus:outline-none focus:ring-2 focus:ring-accent md:h-8">
          {OPEN_LABEL[r.open.kind] ?? "Open source"}
        </Link>
      )}
    </li>
  );
}

export function CheckPanel({ a, machineId }: { a: AnswerCheck; machineId: string | null }) {
  if (!a.results.length) return null;
  return (
    <Card>
      <div className="border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink">Citations checked</h3>
        <p className="mt-0.5 text-xs text-ink-muted">{a.verified_count} of {a.citation_count} checked against your program, manuals and storeroom by fixed rules. Tap one to open its source.</p>
      </div>
      <ul className="divide-y divide-line">{orderedResults(a.results).map((r) => <CheckRow key={r.citation_id} r={r} machineId={machineId} />)}</ul>
    </Card>
  );
}

export function FeedbackBar({ a, send = sendFeedback }: { a: AnswerCheck; send?: typeof sendFeedback }) {
  const [picked, setPicked] = useState<Verdict | null>(a.my_verdict ?? null);
  const [whatWrong, setWhatWrong] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<FeedbackOut | null>(null);
  const [error, setError] = useState<unknown>(null);
  const problem = feedbackProblem(picked, whatWrong);

  async function submit(v: Verdict, reason: string | null) {
    setBusy(true); setError(null);
    try { setDone(await send(a.id, v, reason)); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  function pick(v: Verdict) {
    setPicked(v); setDone(null);
    if (!asksWhatWrong(v)) void submit(v, null);
  }

  return (
    <Card className="px-4 py-3">
      <h3 className="text-sm font-semibold text-ink" id={`fb-${a.id}`}>Was this answer right?</h3>
      <p className="mt-0.5 text-xs text-ink-muted">Your answer counts toward this line&apos;s accuracy. A wrong answer with a reason goes to the machine&apos;s knowledge page for review.</p>
      <div className="mt-3 grid grid-cols-3 gap-2" role="group" aria-labelledby={`fb-${a.id}`}>
        {(["right", "wrong", "partly"] as const).map((v) => (
          <Button key={v} size="md" aria-pressed={picked === v} disabled={busy}
            variant={picked === v ? (v === "wrong" ? "danger" : "primary") : "secondary"}
            className="h-12 text-base md:h-11" onClick={() => pick(v)}>{VERDICT_LABEL[v]}</Button>
        ))}
      </div>
      {picked && asksWhatWrong(picked) && !done && (
        <form className="mt-3 space-y-2" onSubmit={(e) => { e.preventDefault(); if (!problem) void submit(picked, whatWrong); }}>
          <label className="block text-sm font-medium text-ink">
            What was wrong? <span className="font-normal text-ink-muted">(optional; it files a correction for review)</span>
            <textarea value={whatWrong} onChange={(e) => setWhatWrong(e.target.value)} rows={3} maxLength={MAX_WHAT_WRONG}
              placeholder="e.g. The jam is latched on rung 3, not rung 1"
              className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-accent md:text-sm" />
          </label>
          <Button type="submit" variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={busy || problem != null}
            title={problem ?? undefined}>{busy ? "Sending…" : "Send"}</Button>
        </form>
      )}
      {done && <p className="mt-3 text-sm text-ink" role="status">{thanksLine(done.verdict, done.correction_id)}{done.correction_note && !done.correction_id ? ` ${done.correction_note}` : ""}</p>}
      {error != null && <div className="mt-3"><ErrorNotice error={error} /></div>}
    </Card>
  );
}

/** The whole answer: check first, then the banner, the answer, the checks and the feedback buttons. */
export function CitedAnswerView({ a, machineId, children, send }: { a: AnswerCheck; machineId: string | null; children: ReactNode; send?: typeof sendFeedback }) {
  const [showAnyway, setShowAnyway] = useState(false);
  const tone = summaryTone(a);
  const hidden = !a.offered && !showAnyway;
  const before = wrongBeforeLine(a);
  return (
    <div className="space-y-4">
      <div className={cx("rounded-lg border px-4 py-3", BANNER[tone])} role="status">
        <p className="text-sm font-semibold">{a.summary}</p>
        <p className="mt-0.5 text-xs text-ink-muted">{a.label}</p>
      </div>
      {before && (
        <Card className="border-danger px-4 py-3">
          <p className="text-sm text-ink">{before}</p>
          {hidden && <Button size="sm" className="mt-2 h-10 md:h-8" onClick={() => setShowAnyway(true)}>Show the answer anyway</Button>}
        </Card>
      )}
      {a.verify_before_acting && !hidden && (
        <p className="rounded-md border-l-4 border-accent bg-accent-soft px-3 py-2 text-sm text-ink">{a.verify_before_acting}</p>
      )}
      {!hidden && children}
      <CheckPanel a={a} machineId={machineId} />
      <FeedbackBar a={a} send={send} />
    </div>
  );
}

export function CitedAnswer({ feature, machineId, question, answerText, citations, children, check = checkAnswer, send }: CitedAnswerProps) {
  const res = useLoad(() => check({ feature, machine_id: machineId, question: question || "(no question)", answer_text: answerText || "(empty answer)", citations }),
    [feature, machineId, question, answerText, citations]);
  if (res.error != null) {
    return (
      <div className="space-y-4">
        <div className={cx("rounded-lg border px-4 py-3", BANNER.danger)} role="status"><p className="text-sm font-semibold">{CHECK_FAILED}</p></div>
        <ErrorNotice error={res.error} />
        {children}
      </div>
    );
  }
  if (!res.data) {
    return (
      <div className="space-y-3" aria-busy>
        <p className="text-sm text-ink-muted">{CHECKING}</p>
        <Skeleton className="h-16 w-full" /><Skeleton className="h-24 w-full" />
      </div>
    );
  }
  return <CitedAnswerView a={res.data} machineId={machineId} send={send}>{children}</CitedAnswerView>;
}
