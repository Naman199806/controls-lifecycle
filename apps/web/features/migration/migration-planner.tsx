"use client";
import { useState, type FormEvent } from "react";
import { checkReplacement, planMigration } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Skeleton, Table, Td, Th, cx } from "@/components/ui/primitives";
import type { Device, RankedOption } from "@/lib/types";
import { AiBlock, AiLabel, RuleVerdictBadge } from "@/features/verdict/trust";
import { MarkdownView } from "./markdown-view";
import { citationMap, parseCandidates, sortRanked, successorsFor } from "./mock-migration";
import { planMarkdown, planSteps, type Level } from "./plan-steps";
import { PartChip } from "@/components/parts/part-chip";

export const VERDICT_NOTE = "Verdict comes from cited rules; the plan text is AI-written and cannot change a verdict.";

interface Outcome { ranked: RankedOption[]; plan: string | null; warnings: string[] }

/** Deterministic fallback: rule-engine verdict per candidate, ranked without AI. */
async function fallbackRanking(device: Device, candidates: string[]): Promise<RankedOption[]> {
  const opts = await Promise.all(candidates.map(async (c) => ({
    candidate: c, spares: 0, program_refs: [], verdict: await checkReplacement(device, { catalog_number: c }),
  })));
  return sortRanked(opts);
}

const LEVEL_CLS: Record<Level, string> = {
  low: "bg-success-soft text-success",
  medium: "bg-status-eol-soft text-status-eol",
  high: "bg-danger-soft text-danger",
};
const LEVEL_LABEL: Record<Level, string> = { low: "Low", medium: "Medium", high: "High" };

/** Effort / risk badge. Promote to components/ui. */
function LevelBadge({ kind, level }: { kind: "Effort" | "Risk"; level: Level }) {
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium", LEVEL_CLS[level])}>
      <span className="opacity-75">{kind}</span> {LEVEL_LABEL[level]}
    </span>
  );
}

/** Print only the plan document. */
const PRINT_CSS = `@media print {
  html, body { background: #fff !important; }
  body * { visibility: hidden !important; }
  #migration-doc, #migration-doc * { visibility: visible !important; }
  #migration-doc { position: absolute; inset: 0 auto auto 0; width: 100%; max-width: none; padding: 0; box-shadow: none; border: 0; }
  #migration-doc .no-print { display: none !important; }
  #migration-doc a { color: inherit; }
  #migration-doc a[href^="http"]::after { content: " (" attr(href) ")"; font-size: 10px; color: #555; }
}`;

export function MigrationPlanner({ device }: { device: Device }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(() => successorsFor(device.catalog_number).join(", "));
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<Outcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const candidates = parseCandidates(text);
    if (!candidates.length) return;
    setBusy(true); setError(null); setOut(null);
    try {
      let res: Outcome;
      try {
        const r = await planMigration({ installed: device, candidates: candidates.map((c) => ({ catalog_number: c })) });
        const warnings = r.warnings ?? [];
        res = warnings.length || !r.plan_markdown.trim()
          ? { ranked: r.ranked.length ? r.ranked : await fallbackRanking(device, candidates), plan: null, warnings }
          : { ranked: r.ranked, plan: r.plan_markdown, warnings };
      } catch {
        res = { ranked: await fallbackRanking(device, candidates), plan: null, warnings: [] };
      }
      setOut(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rank candidates.");
    } finally {
      setBusy(false);
    }
  }

  const steps = out ? planSteps(device.catalog_number, out.ranked) : [];

  async function copy() {
    if (!out) return;
    try {
      await navigator.clipboard.writeText(planMarkdown(device.catalog_number, out.ranked, steps, out.plan));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  }

  return (
    <div className="grid gap-4">
      <style>{PRINT_CSS}</style>
      <Card aria-labelledby="migration-plan">
        <CardHeader
          title={<span id="migration-plan">Migration plan</span>}
          subtitle="Rank candidate parts with the rule engine, then read the draft plan."
          actions={!open && <Button variant="primary" className="h-10 sm:h-9" onClick={() => setOpen(true)}>Plan migration</Button>}
        />
        {open && (
          <form onSubmit={onSubmit} className="grid gap-3 px-4 py-3">
            <Field label="Candidate catalog numbers" hint="Comma separated or one per line.">
              <textarea rows={3} className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-sm text-ink focus:border-accent focus:outline-none"
                value={text} onChange={(e) => setText(e.target.value)} />
            </Field>
            <div>
              <Button type="submit" variant="primary" className="h-10 sm:h-9" disabled={busy || !parseCandidates(text).length}>
                {busy ? "Planning…" : "Rank candidates"}
              </Button>
            </div>
          </form>
        )}
        {!open && !out && (
          <p className="px-4 py-3 text-sm text-ink-muted">
            {successorsFor(device.catalog_number).length
              ? <>Listed successors: {successorsFor(device.catalog_number).map((s, i) => <span key={s}>{i > 0 && ", "}<PartChip catalog={s} /></span>)}.</>
              : "No listed successor for this part. You can still enter candidates."}
          </p>
        )}
        {error && <div className="px-4 pb-3"><ErrorNotice error={error} /></div>}
        {busy && (
          <div className="grid gap-2 px-4 pb-4" aria-label="Planning">
            <Skeleton className="h-8 w-full" /><Skeleton className="h-8 w-full" /><Skeleton className="h-8 w-2/3" />
          </div>
        )}
      </Card>

      {out && (
        <article id="migration-doc" aria-live="polite" className="rounded-lg border border-line bg-surface shadow-card">
          <div className="no-print flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
            <p className="text-xs text-ink-muted">{VERDICT_NOTE}</p>
            <div className="flex gap-2">
              <Button size="sm" className="h-10 sm:h-7" onClick={copy}>{copied ? "Copied" : "Copy as markdown"}</Button>
              <Button size="sm" variant="ghost" className="h-10 sm:h-7" onClick={() => window.print()}>Print</Button>
            </div>
          </div>
          <div className="mx-auto grid max-w-[72ch] gap-6 px-4 py-6 sm:px-6">
            <header>
              <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">Migration plan</p>
              <h3 className="mt-1 text-xl font-semibold text-ink">Replace <span className="font-mono">{device.catalog_number}</span></h3>
              <p className="mt-1 text-sm text-ink-muted">{device.name} · {device.vendor}</p>
            </header>

            <section>
              <h4 className="mb-2 text-sm font-semibold text-ink">Candidates</h4>
              <div className="hidden md:block">
                <Table>
                  <thead><tr><Th>Candidate</Th><Th>Rule verdict</Th><Th className="text-right">Spares</Th><Th className="text-right">Program refs</Th></tr></thead>
                  <tbody>
                    {out.ranked.map((r) => (
                      <tr key={r.candidate}>
                        <Td><PartChip catalog={r.candidate} /></Td>
                        <Td><RuleVerdictBadge verdict={r.verdict} /></Td>
                        <Td className="text-right tabular-nums">{r.spares}</Td>
                        <Td className="text-right tabular-nums">{r.program_refs?.length ?? 0}</Td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
              <ul className="grid gap-2 md:hidden">
                {out.ranked.map((r) => (
                  <li key={r.candidate} className="rounded-lg border border-line px-3 py-2">
                    <PartChip catalog={r.candidate} />
                    <div className="mt-1.5"><RuleVerdictBadge verdict={r.verdict} /></div>
                    <p className="mt-1.5 text-xs tabular-nums text-ink-muted">Spares {r.spares} · Program refs {r.program_refs?.length ?? 0}</p>
                  </li>
                ))}
              </ul>
            </section>

            <section>
              <h4 className="mb-2 text-sm font-semibold text-ink">Steps</h4>
              <ol className="grid gap-3">
                {steps.map((s, i) => (
                  <li key={i} className="grid grid-cols-[1.75rem_1fr] gap-3">
                    <span className="flex size-7 items-center justify-center rounded-full bg-surface-sunken text-xs font-semibold tabular-nums text-ink-muted">{i + 1}</span>
                    <div>
                      <p className="font-medium text-ink">{s.title}</p>
                      <p className="mt-0.5 text-sm text-ink-muted">{s.detail}</p>
                      <div className="mt-1.5 flex flex-wrap gap-1.5"><LevelBadge kind="Effort" level={s.effort} /><LevelBadge kind="Risk" level={s.risk} /></div>
                    </div>
                  </li>
                ))}
              </ol>
              <p className="mt-2 text-xs text-ink-faint">Effort and risk are derived from the rule verdicts, spares and program references, not from AI.</p>
            </section>

            {out.plan ? (
              <section>
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold text-ink">Plan notes</h4>
                  <AiLabel />
                </div>
                <AiBlock className="px-4 py-3"><MarkdownView md={out.plan} citations={citationMap(out.ranked)} /></AiBlock>
              </section>
            ) : (
              <div role="status" className="rounded-md border border-status-eol/30 bg-status-eol-soft px-3 py-2 text-sm text-ink">
                <p className="font-semibold">AI plan unavailable</p>
                <p>Showing the deterministic ranking from the rule engine only.</p>
                {out.warnings.length > 0 && <ul className="ml-5 list-disc">{out.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
              </div>
            )}
          </div>
        </article>
      )}
    </div>
  );
}
