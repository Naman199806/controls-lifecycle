"use client";
/** One line's scorecard with its sign-off (brief 278): weekly minutes recovered, flags, the confidence statement, the
 *  arithmetic, and approve / dispute / comment. Approved numbers lock with their audit trail. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Table, Td, Th } from "@/components/ui/primitives";
import { Details } from "@/components/ui/page-parts";
import { CONFIDENCE_LABEL, verifyAudit } from "./logic";
import type { Decision, LineScorecard, SignOff } from "./types";

const fmt = (v: number | null) => (v === null ? "n/a" : v.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const TONE = { none: "neutral", low: "danger", moderate: "info", good: "success" } as const;
const STATE_LABEL = { pending: "Waiting for sign-off", approved: "Approved and locked", disputed: "Disputed" } as const;
const STATE_TONE = { pending: "neutral", approved: "success", disputed: "danger" } as const;

export function LineCard({ card, signOff, onDecide }: {
  card: LineScorecard; signOff: SignOff;
  onDecide: (card: LineScorecard, action: Decision, o: { by: string; role: string; comment: string }) => string | null;
}) {
  const state = signOff.states[card.line_id] ?? "pending";
  const locked = state === "approved";
  const [by, setBy] = useState("");
  const [role, setRole] = useState("");
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  const trail = signOff.audit.filter((a) => a.line_id === card.line_id);
  const snap = signOff.snapshots[card.line_id];
  const act = (action: Decision) => {
    const err = onDecide(card, action, { by, role, comment });
    setError(err);
    if (!err) setComment("");
  };
  const shown = locked && snap ? snap.recovered_minutes : card.recovered_minutes;
  return (
    <Card aria-label={`${card.name} scorecard`} data-line={card.line_id} data-state={state}>
      <CardHeader title={card.name} subtitle={card.message}
        actions={<><Badge tone={TONE[card.confidence]}>{CONFIDENCE_LABEL[card.confidence]}</Badge><Badge tone={STATE_TONE[state]}>{STATE_LABEL[state]}</Badge></>} />
      <div className="space-y-4 px-4 py-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <div><p className="text-xs font-medium text-ink-muted">Minutes recovered (clean weeks)</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-ink" data-testid="recovered">{shown === null ? "No number yet" : fmt(shown)}</p></div>
          <div><p className="text-xs font-medium text-ink-muted">Baseline stop minutes per week</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">{fmt(card.baseline_weekly_minutes)}</p></div>
          <div><p className="text-xs font-medium text-ink-muted">Weeks counted / flagged</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">{card.clean_weeks} / {card.flagged_weeks}</p></div>
        </div>
        <p className="text-sm text-ink" data-testid="confidence">{card.confidence_words}</p>

        {card.weeks.length > 0 && (
          <Table caption={`${card.name} week by week`}>
            <thead><tr><Th>Week</Th><Th>Dates</Th><Th>Stop minutes</Th><Th>Recovered</Th><Th>Counted?</Th></tr></thead>
            <tbody>
              {card.weeks.map((w) => (
                <tr key={w.week} data-week={w.week} data-clean={w.clean}>
                  <Td>{w.week}</Td><Td>{w.start} to {w.end}</Td><Td className="tabular-nums">{fmt(w.minutes)}</Td>
                  <Td className="tabular-nums">{fmt(w.recovered_minutes)}</Td>
                  <Td>{w.clean ? "Yes" : <span className="text-danger">No: {w.flags.map((f) => f.message).join(" ")}</span>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}

        <Details summary="How we got this number" hint={card.rule_version}>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-ink">{card.explanation.map((e, i) => <li key={i}>{e}</li>)}</ol>
          <p className="text-xs text-ink-faint">Source: {card.source}</p>
        </Details>

        {locked && snap ? (
          <p className="text-sm text-ink" data-testid="locked-note">
            Approved by {snap.approved_by}, {snap.approved_role}, on {snap.approved_at.slice(0, 10)}. These numbers are locked.
            Audit trail {verifyAudit(signOff.audit) ? "verified" : "does not verify"}.
          </p>
        ) : (
          <form className="space-y-3 border-t border-line pt-3" aria-label={`Sign-off for ${card.name}`} onSubmit={(e) => e.preventDefault()}>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Your name"><Input value={by} onChange={(e) => setBy(e.target.value)} autoComplete="off" /></Field>
              <Field label="Your role"><Input value={role} onChange={(e) => setRole(e.target.value)} autoComplete="off" /></Field>
            </div>
            <Field label="Comment" hint="Needed to dispute. Say what is wrong, for example a week with a rebuild.">
              <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2}
                className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-focus focus:outline-2 focus:outline-focus" />
            </Field>
            {error && <ErrorNotice error={new Error(error)} />}
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="primary" size="sm" className="min-h-11 md:min-h-0" disabled={card.status !== "ok"} onClick={() => act("approve")}>Approve these numbers</Button>
              <Button type="button" size="sm" className="min-h-11 md:min-h-0" onClick={() => act("dispute")}>Dispute</Button>
              <Button type="button" size="sm" className="min-h-11 md:min-h-0" disabled={!comment.trim()} onClick={() => act("comment")}>Add comment</Button>
            </div>
          </form>
        )}

        {trail.length > 0 && (
          <Details summary={`Audit trail (${trail.length})`}>
            <ul className="space-y-1 text-sm text-ink" data-testid="audit">
              {trail.map((a) => (
                <li key={a.seq}>{a.at.slice(0, 16).replace("T", " ")} UTC, {a.by} ({a.role}): {a.action}{a.comment ? `. ${a.comment}` : ""}
                  <span className="ml-2 font-mono text-xs text-ink-faint">{a.hash.slice(0, 8)}</span></li>
              ))}
            </ul>
          </Details>
        )}
      </div>
    </Card>
  );
}
