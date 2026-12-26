"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Badge, Button, ButtonLink, Card, CardHeader, Input, PageHeader, Skeleton, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { MachineTabs } from "@/features/machines/machine-tabs";
import { OpenIncidentLink } from "@/features/incidents/open-incident-link";
import { ConfirmedKnowledge } from "@/features/problem-reports/confirmed-knowledge";
import { PartAvailability } from "@/features/parts/part-availability";
import { CopiaRungLink } from "@/features/partners/view-in-copia";
import type { JobState } from "@/lib/types";
import { useT } from "@/lib/i18n/use-locale";
import { FixesPanel } from "./fixes-panel";
import { askTroubleshoot, countPendingFaultCodes, listFaultCodes, uploadFaultManual } from "./api";
import {
  MAX_QUESTION, aiNote, askProblem, checkedCitations, citationNumbers, extraFound, fileProblem, fmtDowntime,
  jobSummary, likelihoodOf, matchCodes, orderedCitations, orderedSafety, prefillCode, workOrderHref,
} from "./logic";
import type { AnswerItem, FaultJobResult, SafetyLine, TroubleshootAnswer } from "./types";
import { PartChip } from "@/components/parts/part-chip";
import { CitedAnswer } from "@/components/answers/cited-answer";
import { answerText } from "@/components/answers/logic";
import { useHandoff } from "@/features/add-files/use-handoff";

const enc = encodeURIComponent;

function fmtDate(iso: string | null, locale = "en-US"): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(locale === "es" ? "es-US" : "en-US", { dateStyle: "medium" });
}

function Refs({ ids, nums }: { ids: string[]; nums: Map<string, number> }) {
  const { t } = useT();
  const shown = ids.filter((id) => nums.has(id));
  if (!shown.length) return null;
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-baseline">
      {shown.map((id) => (
        <a key={id} href={`#src-${nums.get(id)}`} // Brief 144: scroll to the source without a history entry; Back to a #src URL left the previous page on screen.
          onClick={(e) => { const el = document.getElementById(`src-${nums.get(id)}`); if (el) { e.preventDefault(); el.scrollIntoView({ block: "start" }); } }}
          aria-label={t("troubleshoot.source_aria", { n: nums.get(id) ?? 0 })}
          className="inline-flex min-w-6 items-center justify-center rounded bg-surface-sunken px-1 font-mono text-xs text-accent-strong hover:underline">
          {nums.get(id)}
        </a>
      ))}
    </span>
  );
}

/** Safety text is shown in the source language AND the translation, never the translation alone (brief 131). */
function SafetyBlock({ lines }: { lines: SafetyLine[] }) {
  const { t } = useT();
  if (!lines.length) return null;
  return (
    <section aria-labelledby="safety-h" className="rounded-lg border border-danger bg-danger-soft px-4 py-3">
      <h2 id="safety-h" className="text-sm font-semibold text-danger">{t("troubleshoot.safety_first")}</h2>
      <ul className="mt-2 space-y-2">
        {orderedSafety(lines).map((s) => (
          <li key={s.key} className="text-sm text-ink">
            <span className="font-semibold">{t(`troubleshoot.safety.${s.key}`)}.</span>{" "}
            {s.translation ? (
              <>
                <span lang={s.translation_language ?? undefined}>{s.translation}</span>
                <span className="mt-1 block text-xs text-ink-muted"><span className="font-semibold">{t("troubleshoot.safety_original")}:</span> <span lang="en">{s.text}</span></span>
              </>
            ) : s.text}
            <span className="block text-xs text-ink-muted">{t("troubleshoot.safety_source", { source: s.source })}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Steps({ title, items, nums, ordered }: { title: string; items: AnswerItem[]; nums: Map<string, number>; ordered?: boolean }) {
  if (!items.length) return null;
  const List = ordered ? "ol" : "ul";
  return (
    <Card className="px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <List className={cx("mt-2 space-y-2 text-sm text-ink", ordered ? "list-decimal pl-5" : "")}>
        {items.map((i, n) => <li key={n}>{i.text}<Refs ids={i.sources} nums={nums} /></li>)}
      </List>
    </Card>
  );
}

function Causes({ items, nums }: { items: AnswerItem[]; nums: Map<string, number> }) {
  const { t } = useT();
  if (!items.length) return null;
  return (
    <Card className="px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">{t("troubleshoot.causes_title")} <span className="font-normal text-ink-muted">{t("troubleshoot.causes_sub")}</span></h2>
      <ol className="mt-2 space-y-2">
        {items.map((i, n) => {
          const l = likelihoodOf(i);
          return (
            <li key={n} className="flex flex-col gap-1 text-sm text-ink sm:flex-row sm:items-baseline sm:gap-2">
              <span className="shrink-0"><Badge tone={l === "high" ? "accent" : "neutral"}>{t(`troubleshoot.likelihood.${l}`)}</Badge></span>
              <span>{i.text}<Refs ids={i.sources} nums={nums} /></span>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

function PartsPanel({ a, nums, plantId }: { a: TroubleshootAnswer; nums: Map<string, number>; plantId: string }) {
  const { t } = useT();
  if (!a.parts.length) return null;
  return (
    <Card>
      <CardHeader title={t("troubleshoot.parts_title")} subtitle={t("troubleshoot.parts_sub")} />
      <ul className="divide-y divide-line">
        {a.parts.map((p) => (
          <li key={p.catalog_number} className="space-y-2 px-4 py-3">
            <div className="min-w-0">
              <PartChip catalog={p.catalog_number} plantId={plantId} />
              <div className="text-xs text-ink-muted">{[p.description, p.manufacturer].filter(Boolean).join(" · ") || "—"}</div>
              <div className="text-xs text-ink-faint">{p.why}<Refs ids={[p.source]} nums={nums} /></div>
            </div>
            <PartAvailability catalogNumber={p.catalog_number} plantId={plantId} from="troubleshoot" />
          </li>
        ))}
      </ul>
    </Card>
  );
}

function LastTimePanel({ a, nums }: { a: TroubleshootAnswer; nums: Map<string, number> }) {
  const { t, locale } = useT();
  if (!a.last_time.length) return null;
  return (
    <Card data-tour="last-time">
      <CardHeader title={t("troubleshoot.last_time_title")} subtitle={t("troubleshoot.last_time_sub")} />
      <ul className="divide-y divide-line">
        {a.last_time.map((w) => (
          <li key={w.work_order} className="px-4 py-3 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-ink-muted">
              <span className="font-mono text-ink">{w.work_order}</span>
              <span>{fmtDate(w.opened_at, locale)}</span>
              {fmtDowntime(w.downtime_minutes) && <span>· {fmtDowntime(w.downtime_minutes)}</span>}
              <Refs ids={[w.source]} nums={nums} />
            </div>
            <p className="mt-0.5 text-ink">{w.description ?? t("troubleshoot.no_description")}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** The files' own words for the question, with the page: the answer a person gets with AI off (brief 355). */
function FoundPanel({ a }: { a: TroubleshootAnswer }) {
  const { t } = useT();
  const found = extraFound(a);
  if (!found.length) return null;
  return (
    <Card>
      <CardHeader title={t("troubleshoot.found_title")} subtitle={t("troubleshoot.found_sub")} />
      <ul className="divide-y divide-line">
        {found.map((f, n) => (
          <li key={`${f.source_id}-${n}`} className="px-4 py-3">
            <div className="text-sm font-medium text-ink">{f.label}</div>
            <q className="mt-1 block whitespace-pre-line break-words font-mono text-xs text-ink-muted">{f.quote.replace(/ {2,}/g, "  ")}</q>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** A weak match, kept clearly apart from an answer: the page's own words, for the person to check (brief 356). */
function MightBePanel({ a }: { a: TroubleshootAnswer }) {
  const { t } = useT();
  if (!a.might_be?.length) return null;
  return (
    <section aria-labelledby="might-be-title" className="rounded-lg border border-dashed border-line-strong px-4 py-3">
      <h2 id="might-be-title" className="text-sm font-semibold text-ink-muted">{t("troubleshoot.might_title")}</h2>
      <p className="mt-1 text-xs text-ink-muted">{t("troubleshoot.might_sub")}</p>
      <ul className="mt-2 space-y-3">
        {a.might_be.map((f, n) => (
          <li key={`${f.source_id}-${n}`}>
            <div className="text-sm text-ink">{f.label}</div>
            <q className="mt-1 block whitespace-pre-line break-words font-mono text-xs text-ink-muted">{f.quote.replace(/ {2,}/g, "  ")}</q>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Sources({ a, nums }: { a: TroubleshootAnswer; nums: Map<string, number> }) {
  const { t } = useT();
  const cits = orderedCitations(a);
  if (!cits.length) return null;
  return (
    <Card>
      <CardHeader title={t("troubleshoot.sources_title")} subtitle={t("troubleshoot.sources_sub")} />
      <ol className="divide-y divide-line">
        {cits.map((c) => (
          <li key={c.id} id={`src-${nums.get(c.id)}`} className="scroll-mt-20 px-4 py-3">
            <div className="flex items-baseline gap-2 text-sm">
              <span className="font-mono text-xs text-ink-muted">{nums.get(c.id)}</span>
              <span className="font-medium text-ink">{c.label}</span>
              {c.kind === "plc" && <CopiaRungLink machineId={a.machine_id} />}
            </div>
            {c.quote && <q className="mt-1 block whitespace-pre-line font-mono text-xs text-ink-muted">{c.quote.replace(/ {2,}/g, "  ")}</q>}
            {c.quote && c.gist && (
              <p className="mt-1 text-xs text-ink-muted">
                <span className="font-semibold">{c.gist_label ?? t("troubleshoot.gist")}:</span> {c.gist}
              </p>
            )}
          </li>
        ))}
      </ol>
    </Card>
  );
}

function AnswerView({ a, plantId }: { a: TroubleshootAnswer; plantId: string }) {
  const { t } = useT();
  const nums = useMemo(() => citationNumbers(a), [a]);
  const checked = useMemo(() => checkedCitations(a), [a]);
  if (a.refused) {
    return (
      <div className="space-y-4" aria-live="polite">
        <Card className="border-danger px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">{t("troubleshoot.refused_title")}</h2>
          <p className="mt-1 text-sm text-ink">{a.refusal_translated ?? a.refusal}</p>
          {a.refusal_translated && a.refusal && (
            <p className="mt-1 text-xs text-ink-muted"><span className="font-semibold">{t("troubleshoot.refusal_original")}:</span> <span lang="en">{a.refusal}</span></p>
          )}
        </Card>
        <SafetyBlock lines={a.safety} />
      </div>
    );
  }
  const note = aiNote(a);
  const text = answerText([...a.causes, ...a.checks, ...a.fix_steps].map((i) => i.text).concat(a.not_covered ?? ""));
  return (
    <CitedAnswer feature="troubleshoot" machineId={a.machine_id} question={[a.fault_code, a.question].filter(Boolean).join(" ")}
      answerText={text} citations={checked}>
    <div className="space-y-4" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">{a.label}</Badge>
        {a.fault_code && <span className="font-mono text-sm text-ink">{a.fault_code}</span>}
      </div>
      {note && <p className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">{note}</p>}
      <SafetyBlock lines={a.safety} />
      {a.not_covered && (
        <Card className="px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">{t("troubleshoot.not_covered_title")}</h2>
          <p className="mt-1 text-sm text-ink-muted">{a.not_covered_translated ?? a.not_covered}</p>
        </Card>
      )}
      <MightBePanel a={a} />
      <Causes items={a.causes} nums={nums} />
      <Steps title={t("troubleshoot.checks_title")} items={a.checks} nums={nums} ordered />
      <Steps title={t("troubleshoot.fix_title")} items={a.fix_steps} nums={nums} ordered />
      <FoundPanel a={a} />
      <PartsPanel a={a} nums={nums} plantId={plantId} />
      <LastTimePanel a={a} nums={nums} />
      <Sources a={a} nums={nums} />
    </div>
    </CitedAnswer>
  );
}

function Library({ machineId, onPick }: { machineId: string; onPick: (code: string) => void }) {
  const lib = useLoad(() => listFaultCodes(machineId), [machineId]);
  const pending = useLoad(() => countPendingFaultCodes(machineId), [machineId]);
  const [job, setJob] = useState<JobState | null>(null);
  const [up, setUp] = useState<{ result?: FaultJobResult; error?: unknown; filename?: string }>({});
  const input = useRef<HTMLInputElement>(null);
  const busy = job === "queued" || job === "running";

  async function onFile(file: File) {
    const problem = fileProblem(file);
    setJob(null);
    if (problem) { setUp({ error: new Error(problem), filename: file.name }); return; }
    setUp({ filename: file.name });
    try {
      const result = await uploadFaultManual(machineId, file, { onState: setJob });
      setUp({ result, filename: file.name }); pending.reload(); lib.reload();
    } catch (error) { setUp({ error, filename: file.name }); }
  }
  useHandoff("manual", (f) => void onFile(f));

  return (
    <Card>
      <CardHeader title="Fault-code library"
        subtitle="Read from the machine's manuals. A person confirms each code in Review."
        actions={<>
          <input ref={input} type="file" className="sr-only" aria-label="Manual PDF with alarm tables" accept=".pdf,application/pdf"
            disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
          <Button size="sm" className="h-10 md:h-8" disabled={busy} onClick={() => input.current?.click()}>
            {busy ? "Reading…" : "Read a manual"}
          </Button>
        </>} />
      <div className="space-y-3 px-4 py-3">
        {(job || up.result || up.error != null) && (
          <div className="space-y-1" aria-live="polite">
            {up.filename && <p className="text-xs font-medium text-ink">{up.filename}</p>}
            <JobProgress state={job} />
            {up.result && <ul className="text-sm text-ink">{jobSummary(up.result).map((s) => <li key={s}>{s}</li>)}</ul>}
            {up.error != null && <ErrorNotice error={up.error} />}
          </div>
        )}
        {lib.error != null ? <ErrorNotice error={lib.error} /> : !lib.data ? <Skeleton className="h-10 w-full" /> : lib.data.length === 0 ? (
          <p className="text-sm text-ink-muted">No confirmed fault codes yet. Read a manual with an alarm table, then confirm its codes in Review.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {lib.data.map((f) => (
              <button key={f.id} type="button" onClick={() => onPick(f.code)} title={f.meaning ?? undefined}
                className="inline-flex h-10 items-center gap-1.5 rounded-md border border-line bg-surface px-2.5 text-sm hover:border-line-strong md:h-8">
                <span className="font-mono">{f.code}</span><span className="max-w-40 truncate text-ink-muted">{f.meaning}</span>
              </button>
            ))}
          </div>
        )}
        {!!pending.data && (
          <p className="text-xs text-ink-muted">
            {pending.data} code{pending.data === 1 ? "" : "s"} waiting for review. <Link href="/review" className="font-medium text-accent-strong hover:underline">Open Review</Link>
          </p>
        )}
      </div>
    </Card>
  );
}

export function TroubleshootView({ machineId }: { machineId: string }) {
  const { locale } = useT();
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const lib = useLoad(() => listFaultCodes(machineId), [machineId]);
  const search = useSearchParams();
  const codeParam = prefillCode({ code: search.get("code"), fault: search.get("fault") });
  const [code, setCode] = useState(codeParam);
  const [seenCode, setSeenCode] = useState(codeParam);
  const [fixCode, setFixCode] = useState(codeParam);
  if (codeParam !== seenCode) {   // a new ?code= or ?fault= while the page is open (adjusting state during render, not in an effect)
    setSeenCode(codeParam);
    if (codeParam) { setCode(codeParam); setFixCode(codeParam); }
  }
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<TroubleshootAnswer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const answerRef = useRef<HTMLDivElement>(null);
  const problem = askProblem(code, question);
  const picks = useMemo(() => matchCodes(lib.data ?? [], code).filter((f) => f.code !== code.trim()), [lib.data, code]);

  async function ask() {
    if (problem) return;
    setAsking(true); setError(null); setAnswer(null); setFixCode(code.trim());
    try {
      setAnswer(await askTroubleshoot(machineId, code, question, locale));
      requestAnimationFrame(() => answerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (e) { setError(e); } finally { setAsking(false); }
  }

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading machine" />;
  const { machine, line, plant } = ctx.data;

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: machine.name, href: `/machines/${enc(machine.id)}` },
        { label: "Troubleshoot" },
      ]} />
      <PageHeader title={machine.name} eyebrow={<>{line.name} · {plant.name}</>}
        description="Ask about a fault code or a symptom. Answers come from this machine's manuals, fault tables, parts and work orders, and cite them. Read-only: nothing is written to the machine."
        actions={<span className="flex flex-wrap gap-2"><ButtonLink href={`/machines/${encodeURIComponent(machine.id)}/fault-trace${code ? `?code=${encodeURIComponent(code)}` : ""}`} size="sm">Show PLC logic</ButtonLink><OpenIncidentLink machineId={machine.id} source="troubleshoot" code={code || undefined} /><ButtonLink href={workOrderHref(machine.id, code || undefined)} size="sm">Create work order</ButtonLink></span>} />
      <MachineTabs machineId={machine.id} lineId={line.id} />
      {code && <div className="mb-4"><ConfirmedKnowledge machineId={machine.id} faultCode={code} /></div>}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          <Card className="px-4 py-3">
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void ask(); }}>
              <label className="block text-sm font-medium text-ink">
                Fault code on the screen
                <Input value={code} onChange={(e) => setCode(e.target.value)} maxLength={40} placeholder="e.g. E-101"
                  autoCapitalize="characters" autoCorrect="off" spellCheck={false} className="mt-1 font-mono text-base md:text-sm" />
              </label>
              {picks.length > 0 && (
                <div className="flex flex-wrap gap-2" aria-label="Matching fault codes">
                  {picks.map((f) => (
                    <button key={f.id} type="button" onClick={() => setCode(f.code)}
                      className="inline-flex h-10 items-center gap-1.5 rounded-md bg-surface-sunken px-2.5 text-sm md:h-8">
                      <span className="font-mono">{f.code}</span><span className="text-ink-muted">{f.meaning}</span>
                    </button>
                  ))}
                </div>
              )}
              <label className="block text-sm font-medium text-ink">
                What is happening? <span className="font-normal text-ink-muted">(optional with a code)</span>
                <textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={MAX_QUESTION} rows={3}
                  placeholder="e.g. Press stopped mid-stroke, ram will not return"
                  className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-accent md:text-sm" />
              </label>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Button type="submit" variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={asking || problem != null}
                  title={problem ?? undefined}>{asking ? "Looking it up…" : "Ask"}</Button>
                <p className="text-xs text-ink-muted">AI explains and cites its sources. It never says a part is compatible, and never advises bypassing a safety device.</p>
              </div>
            </form>
          </Card>

          {fixCode && <FixesPanel machineId={machine.id} code={fixCode} />}

          <div ref={answerRef} className="scroll-mt-4">
            {error != null && <ErrorNotice error={error} />}
            {asking && <div className="space-y-3" aria-busy><Skeleton className="h-24 w-full" /><Skeleton className="h-32 w-full" /><Skeleton className="h-24 w-full" /></div>}
            {answer && <AnswerView a={answer} plantId={plant.id} />}
          </div>
        </div>
        <aside className="min-w-0 space-y-4">
          <Library machineId={machine.id} onPick={(c) => { setCode(c); setAnswer(null); }} />
        </aside>
      </div>
    </div>
  );
}
