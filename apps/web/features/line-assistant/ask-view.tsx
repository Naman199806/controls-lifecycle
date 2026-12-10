"use client";
import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, Skeleton, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { askLine, getSuggestions } from "./api";
import {
  KIND_LABEL, MAX_QUESTION, REFUSAL_TITLE, aiNote, askProblem, citationNumbers, droppedNote, orderedCitations, safeHref,
  segments,
} from "./logic";
import type { Evidence, LineAnswer, MissingData } from "./types";

/** A number in an evidence line: a chip that jumps to the source holding it. */
function NumberChip({ text, n, label }: { text: string; n: number | undefined; label: string | undefined }) {
  if (n == null) return <span className="tabular-nums font-semibold">{text}</span>;
  return (
    <a href={`#ask-src-${n}`} title={label ? `From: ${label}` : undefined} aria-label={`${text}, from source ${n}`}
      className="inline-flex items-baseline gap-0.5 rounded bg-accent-soft px-1 font-semibold tabular-nums text-ink underline decoration-accent decoration-1 underline-offset-2 hover:bg-surface-sunken">
      {text}<sup className="font-mono text-[10px] font-normal text-accent-strong">{n}</sup>
    </a>
  );
}

function EvidenceLine({ e, nums, labels }: { e: Evidence; nums: Map<string, number>; labels: Map<string, string> }) {
  return (
    <li className="py-2.5 text-sm leading-6 text-ink">
      {segments(e).map((s, i) => "source" in s
        ? <NumberChip key={i} text={s.text} n={nums.get(s.source)} label={labels.get(s.source)} />
        : <span key={i}>{s.text}</span>)}
      <span className="ml-1.5 inline-flex flex-wrap gap-1 align-baseline">
        {e.sources.filter((id) => nums.has(id)).map((id) => (
          <a key={id} href={`#ask-src-${nums.get(id)}`} aria-label={`Source ${nums.get(id)}`}
            className="inline-flex min-w-6 items-center justify-center rounded bg-surface-sunken px-1 font-mono text-xs text-accent-strong hover:underline">
            {nums.get(id)}
          </a>
        ))}
      </span>
    </li>
  );
}

function MissingList({ items }: { items: MissingData[] }) {
  if (!items.length) return null;
  return (
    <ul className="mt-2 space-y-1.5">
      {items.map((m) => (
        <li key={m.section} className="text-sm"><span className="font-medium text-ink">{m.label}.</span>{" "}
          <span className="text-ink-muted">{m.import_hint}</span></li>
      ))}
    </ul>
  );
}

/** One answer with its trust label, evidence and numbered sources. Also used by Machine › Now (brief 143). */
export function AnswerView({ a }: { a: LineAnswer }) {
  const nums = useMemo(() => citationNumbers(a), [a]);
  const labels = useMemo(() => new Map(a.citations.map((c) => [c.id, c.label])), [a]);
  if (a.refused) {
    return (
      <Card className="border-danger px-4 py-3" aria-live="polite">
        <h2 className="text-sm font-semibold text-ink">{a.refusal_kind ? REFUSAL_TITLE[a.refusal_kind] : "Not something I can answer"}</h2>
        <p className="mt-1 text-sm text-ink">{a.refusal}</p>
      </Card>
    );
  }
  const note = aiNote(a.ai_status);
  const dropped = droppedNote(a.dropped.length);
  return (
    <div className="space-y-4" aria-live="polite">
      <Card className="px-4 py-3">
        {/* Badge styling, but it wraps: the trust label is long for a 390px screen. */}
        <p className="inline-block rounded bg-accent-soft px-1.5 py-0.5 text-xs font-medium text-accent-strong">{a.label}</p>
        {note && <p className="mt-2 rounded-md bg-info-soft px-3 py-2 text-sm text-info">{note}</p>}
        {a.summary && <p className="mt-3 text-base leading-7 text-ink">{a.summary}</p>}
        {a.evidence.length > 0 && (
          <>
            <h2 className="mt-3 text-xs font-medium uppercase tracking-wide text-ink-muted">Evidence</h2>
            <ul className="divide-y divide-line">
              {a.evidence.map((e, i) => <EvidenceLine key={i} e={e} nums={nums} labels={labels} />)}
            </ul>
          </>
        )}
        {a.actions.length > 0 && (
          <div className="mt-3 flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:flex-wrap">
            {a.actions.map((x) => safeHref(x.href) && (
              <ButtonLink key={x.href} href={safeHref(x.href)!} variant={x.kind === "proposal" ? "primary" : "secondary"}
                className="w-full sm:w-auto">{x.label}</ButtonLink>
            ))}
          </div>
        )}
        {dropped && <p className="mt-3 text-xs text-ink-muted">{dropped}</p>}
      </Card>
      {(a.not_covered || a.missing.length > 0) && (
        <Card className="px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Not on file</h2>
          {a.not_covered && <p className="mt-1 text-sm text-ink-muted">{a.not_covered}</p>}
          <MissingList items={a.missing} />
        </Card>
      )}
      {a.citations.length > 0 && (
        <Card>
          <CardHeader title="Sources" subtitle="Every number above links to one of these" />
          <ol className="divide-y divide-line">
            {orderedCitations(a).map((c) => {
              const href = safeHref(c.href);
              return (
                <li key={c.id} id={`ask-src-${nums.get(c.id)}`} className="flex scroll-mt-20 items-baseline gap-2 px-4 py-2.5 text-sm">
                  <span className="w-5 shrink-0 font-mono text-xs text-ink-muted">{nums.get(c.id)}</span>
                  <span className="shrink-0"><Badge>{KIND_LABEL[c.kind] ?? c.kind}</Badge></span>
                  {href ? <Link href={href} className="min-w-0 break-words font-medium text-ink underline-offset-2 hover:underline">{c.label}</Link>
                    : <span className="min-w-0 break-words font-medium text-ink">{c.label}</span>}
                </li>
              );
            })}
          </ol>
        </Card>
      )}
    </div>
  );
}

export function AskView({ lineId, lineName }: { lineId: string; lineName: string }) {
  const sugg = useLoad(() => getSuggestions(lineId), [lineId]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<LineAnswer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const answerRef = useRef<HTMLDivElement>(null);
  const problem = askProblem(question);

  async function ask(q: string) {
    if (askProblem(q)) return;
    setQuestion(q); setAsking(true); setError(null); setAnswer(null);
    try {
      setAnswer(await askLine(lineId, q));
      requestAnimationFrame(() => answerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (e) { setError(e); } finally { setAsking(false); }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0 space-y-4">
        <Card className="px-4 py-3">
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void ask(question); }}>
            <label className="block text-sm font-medium text-ink">
              Ask about {lineName}
              <textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={MAX_QUESTION} rows={2}
                placeholder="e.g. Why was OEE down on Tuesday? What should we fix first?"
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(question); } }}
                className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-accent md:text-sm" />
            </label>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <Button type="submit" variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={asking || problem != null}
                title={problem ?? undefined}>{asking ? "Looking it up…" : "Ask"}</Button>
              <p className="text-xs text-ink-muted">Answers come only from this line&apos;s data and cite it. Read-only: nothing is written to the plant.</p>
            </div>
          </form>
          <div className="mt-3 border-t border-line pt-3">
            <h2 className="text-xs font-medium uppercase tracking-wide text-ink-muted">Suggested questions</h2>
            {sugg.error != null ? <ErrorNotice error={sugg.error} /> : !sugg.data ? <Skeleton className="mt-2 h-10 w-full" /> : (
              <div className="mt-2 flex flex-wrap gap-2">
                {sugg.data.items.map((s) => (
                  <button key={s.question} type="button" onClick={() => void ask(s.question)} disabled={asking} title={s.why}
                    className={cx("inline-flex min-h-10 items-center rounded-md border border-line bg-surface px-3 py-1.5 text-left text-sm text-ink",
                      "hover:border-line-strong hover:bg-surface-sunken disabled:opacity-50 md:min-h-8")}>
                    {s.question}
                  </button>
                ))}
              </div>
            )}
          </div>
        </Card>
        <div ref={answerRef} className="scroll-mt-4">
          {error != null && <ErrorNotice error={error} />}
          {asking && <div className="space-y-3" aria-busy><Skeleton className="h-28 w-full" /><Skeleton className="h-40 w-full" /></div>}
          {answer && <AnswerView a={answer} />}
          {!answer && !asking && error == null && (
            <p className="px-1 text-sm text-ink-muted">Pick a suggested question or type your own. Every number in the answer links to the KPI period, stop, flag rule, work order or proposal it came from.</p>
          )}
        </div>
      </div>
      <aside className="min-w-0 space-y-4">
        <Card className="px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">How answers are checked</h2>
          <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm text-ink-muted">
            <li>Numbers come only from the KPI rules, stop records, SPC flags, work orders and the payback calculator.</li>
            <li>Lines without a source, or with a number no source holds, are removed.</li>
            <li>Never advises bypassing a safety device, never writes to the plant, never says a part is compatible.</li>
          </ul>
        </Card>
        {sugg.data && sugg.data.missing.length > 0 && (
          <Card className="px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Add data to answer more</h2>
            <MissingList items={sugg.data.missing} />
          </Card>
        )}
      </aside>
    </div>
  );
}
