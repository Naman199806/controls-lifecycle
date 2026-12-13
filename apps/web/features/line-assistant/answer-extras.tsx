"use client";
import Link from "next/link";
import { useState } from "react";
import { Button, ButtonLink, Card, cx } from "@/components/ui/primitives";
import type { Role } from "../roles/logic";
import { sendFeedback } from "./api";
import { FEEDBACK_NOTE_MAX, KIND_LABEL, RATINGS, feedbackProblem, orderedCitations, safeHref, whoToAsk, citationNumbers } from "./logic";
import type { LineAnswer, Rating } from "./types";

/** Numbered source chips: each opens its source (manual page, PLC rung, work order, stop) at that spot. */
export function SourceChips({ a }: { a: LineAnswer }) {
  const nums = citationNumbers(a);
  const items = orderedCitations(a);
  if (!items.length) return null;
  return (
    <ul aria-label="Sources" className="mt-3 flex flex-wrap gap-2">
      {items.map((c) => {
        const n = nums.get(c.id);
        const href = safeHref(c.href);
        const cls = "inline-flex min-h-10 max-w-full items-center gap-1.5 rounded-md border border-line bg-surface px-2 py-1 text-xs text-ink hover:border-line-strong hover:bg-surface-sunken md:min-h-7";
        const inner = (
          <>
            <span className="font-mono font-semibold text-accent-strong">{n}</span>
            <span className="text-ink-muted">{KIND_LABEL[c.kind] ?? c.kind}</span>
            <span className="min-w-0 truncate">{c.label}</span>
          </>
        );
        return (
          <li key={c.id} className="min-w-0 max-w-full">
            {href
              ? <Link href={href} className={cls} aria-label={`Open source ${n}: ${c.label}`}>{inner}</Link>
              : <a href={`#ask-src-${n}`} className={cls} aria-label={`Source ${n}: ${c.label}`}>{inner}</a>}
          </li>
        );
      })}
    </ul>
  );
}

/** "Not enough data" and "no source": the answer says plainly what is missing instead of guessing. */
export function NoSourceCard({ a, role, lineId }: { a: LineAnswer; role: Role | null; lineId?: string }) {
  const noData = a.missing.length > 0;
  return (
    <Card className="border-line-strong px-4 py-3" aria-live="polite">
      <h2 className="text-sm font-semibold text-ink">{noData ? "Not enough data on this machine yet" : "No source for this answer"}</h2>
      <p className="mt-1 text-sm text-ink">
        {a.not_covered ?? "The data on file for this line does not answer this."}
        {" "}Nothing here is a guess: without a record to cite, no answer is given.
      </p>
      {noData && (
        <ul className="mt-2 space-y-1.5">
          {a.missing.map((m) => (
            <li key={m.section} className="text-sm"><span className="font-medium text-ink">{m.label}.</span>{" "}
              <span className="text-ink-muted">{m.import_hint}</span></li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-sm text-ink"><span className="font-medium">Who to ask:</span> {whoToAsk(role)}</p>
      {lineId && (
        <ButtonLink href={`/lines/${encodeURIComponent(lineId)}/members`} variant="secondary" className="mt-3 w-full sm:w-auto">
          See who is on this line
        </ButtonLink>
      )}
    </Card>
  );
}

/** Right / Partly / Wrong with an optional note. Partly and Wrong reach the review queue on the server. */
export function AnswerFeedback({ lineId, a }: { lineId: string; a: LineAnswer }) {
  const [rating, setRating] = useState<Rating | null>(null);
  const [note, setNote] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const problem = feedbackProblem(rating, note);

  async function send() {
    if (!rating || problem) return;
    setState("sending");
    try { await sendFeedback(lineId, a.question, { rating, note }); setState("sent"); } catch { setState("error"); }
  }

  if (state === "sent") {
    return (
      <p role="status" className="px-1 text-sm text-ink-muted">
        {rating === "right" ? "Thanks, noted." : "Thanks. This answer is in the review queue so someone can check it."}
      </p>
    );
  }
  return (
    <Card className="px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Was this answer right?</h2>
      <div role="group" aria-label="Rate this answer" className="mt-2 flex flex-wrap gap-2">
        {RATINGS.map((r) => (
          <button key={r.key} type="button" aria-pressed={rating === r.key} onClick={() => setRating(r.key)}
            className={cx("inline-flex min-h-10 min-w-20 items-center justify-center rounded-md border px-3 text-sm font-medium md:min-h-8",
              rating === r.key ? "border-accent bg-accent-soft text-accent-strong" : "border-line bg-surface text-ink hover:border-line-strong")}>
            {r.label}
          </button>
        ))}
      </div>
      {rating && (
        <div className="mt-3 space-y-2">
          <label className="block text-sm text-ink">
            {rating === "right" ? "Anything to add? (optional)" : "What was off? (optional)"}
            <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={FEEDBACK_NOTE_MAX} rows={2}
              className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink focus:outline-none focus:ring-2 focus:ring-accent md:text-sm" />
          </label>
          {state === "error" && <p className="text-sm text-danger">Could not send that. Try again.</p>}
          <Button type="button" variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={state === "sending" || problem != null}
            onClick={() => void send()}>{state === "sending" ? "Sending…" : "Send feedback"}</Button>
        </div>
      )}
    </Card>
  );
}

