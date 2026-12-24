"use client";
/** Settings > Plan (brief 115): the free pilot with its agreed success criteria, the results PDF, quotes and the
 *  order form, and the plant's system integrator. Brief 116: the pilot's stage and days left, the IT review that
 *  must approve before the clock starts, and plant pricing only once the pilot is over. Prices and "meets the target" come from rules.pricing on the API;
 *  a person confirms every criterion. No payment is taken here: no card or bank fields, by design. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select, Stat } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { CopyButton, Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import {
  addEvidence, confirmCriterion, createQuote, downloadOrderForm, downloadQuote, downloadResults, getItReview, getPlan, getResults,
  getPlantPlan, getPricing, itReviewNotNeeded, sendItPack, setReferral, signQuote, startPilot,
} from "./api";
import { ResultsPanel } from "@/features/impact/results-panel";
import { FirstDayHint } from "@/features/onboarding/first-day-empty";
import { ItReviewCard, PilotStages } from "./it-review-card";
import {
  criterionState, dateLabel, KIND_LABEL, money, MONTHS, quoteStatusBadge, targetLabel, validatePicks,
  validateReferral, validateSign, visiblePrices,
} from "./logic";
import type {
  CriterionInfo, CriterionPick, ItReviewAdmin, PaidKind, PilotClock, PlanCriterion, PlanDetail, PlantPlan, Quote,
} from "./types";
import { Needs } from "@/features/write-access/needs";

const READ_ONLY = "Read-only: Racklore reads your files and systems and never writes to a PLC, MES or CMMS.";
const link = "font-medium text-accent-strong underline-offset-2 hover:underline";

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); return true; } catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  return { busy, error, run, setError };
}

/* ---------- Messaging: the free pilot first, then the per-line price, then the CMMS ---------- */
function PriceStrip({ page }: { page: PlantPlan }) {
  const [lead, price, cmms] = page.messaging;
  return (
    <Card className="px-4 py-3">
      <p className="text-base font-semibold text-ink">{lead}</p>
      <p className="mt-1 text-sm text-ink-muted">{price}</p>
      <p className="mt-1 text-sm text-ink-muted">{cmms}</p>
    </Card>
  );
}

/* ---------- Start a pilot ---------- */
function StartPilot({ plantId, criteria, onDone }: { plantId: string; criteria: CriterionInfo[]; onDone: () => void }) {
  const lines = useLoad(() => listLines(plantId), [plantId]);
  const [lineId, setLineId] = useState("");
  const [review, setReview] = useState<"it" | "none">("it");
  const [byName, setByName] = useState("");
  const [fy, setFy] = useState(1);
  const [picks, setPicks] = useState<CriterionPick[]>([]);
  const act = useAction();
  const invalid = !lineId && !lines.data?.length ? "Add a line to this plant first."
    : validatePicks(picks, criteria) ?? (review === "none" && !byName.trim() ? "Enter your name: it is kept as the person who said no review is needed." : null);

  function toggle(key: string) {
    setPicks((p) => (p.some((x) => x.key === key) ? p.filter((x) => x.key !== key) : [...p, { key }]));
  }
  function setTarget(key: string, v: string) {
    setPicks((p) => p.map((x) => (x.key === key ? { ...x, target: v === "" ? null : Number(v) } : x)));
  }

  return (
    <Card>
      <CardHeader title="Start your free pilot" subtitle="One line, 30 days, counted from the day your IT approves. Agree 2 or 3 success criteria now; a person at the plant confirms each one." />
      <Needs action="plant_settings.edit" block><form className="space-y-4 px-4 py-3" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { act.setError(new Error(invalid)); return; }
        const ok = await act.run(async () => {
          const d = await startPilot(plantId, { line_id: lineId || lines.data![0].id, start_date: null,
            fiscal_year_start_month: fy, criteria: picks });
          // Brief 116: no clock until IT approves (or the plant says no review is needed).
          if (review === "it") await sendItPack(d.plan.id, {});
          else await itReviewNotNeeded(d.plan.id, { by_name: byName });
        });
        if (ok) onDone();
      }}>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Pilot line">
            <Select value={lineId || lines.data?.[0]?.id || ""} onChange={(e) => setLineId(e.target.value)} disabled={!lines.data?.length}>
              {(lines.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
          <Field label="IT review" hint={review === "it" ? "You get a link for IT; day 1 is the day they approve" : "The clock starts today"}>
            <Select value={review} onChange={(e) => setReview(e.target.value as "it" | "none")}>
              <option value="it">IT reviews first</option>
              <option value="none">No IT review needed</option>
            </Select>
          </Field>
          <Field label="Budget year starts in" hint="Quotes start on this month">
            <Select value={fy} onChange={(e) => setFy(Number(e.target.value))}>
              {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
            </Select>
          </Field>
        </div>
        {review === "none" && (
          <Field label="Your name" hint="Kept with the pilot as the person who said no review is needed">
            <Input maxLength={120} className="sm:w-72" value={byName} onChange={(e) => setByName(e.target.value)} autoComplete="name" />
          </Field>
        )}
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Success criteria ({picks.length} of 2 to 3 picked)</legend>
          <ul className="grid gap-2">
            {criteria.map((c) => {
              const picked = picks.find((p) => p.key === c.key);
              return (
                <li key={c.key} className={cx("rounded-md border px-3 py-2", picked ? "border-accent bg-accent-soft" : "border-line")}>
                  <label className="flex min-h-10 cursor-pointer items-start gap-2 text-sm">
                    <input type="checkbox" className="mt-1 accent-accent" checked={!!picked} onChange={() => toggle(c.key)}
                      disabled={!picked && picks.length >= 3} />
                    <span className="min-w-0 flex-1">
                      <span className="block text-ink">{c.label}</span>
                      <span className="block text-xs text-ink-muted">Evidence: {c.evidence_hint}</span>
                    </span>
                  </label>
                  {picked && (
                    <div className="mt-2 flex items-center gap-2 pl-6 text-xs text-ink-muted">
                      <label htmlFor={`t-${c.key}`}>Target</label>
                      <Input id={`t-${c.key}`} type="number" min={0} max={c.max_target} step="any" className="w-24 tabular-nums"
                        placeholder={String(c.default_target)} value={picked.target ?? ""} onChange={(e) => setTarget(c.key, e.target.value)} />
                      <span>{c.unit === "percent" ? "%" : c.unit}</span>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </fieldset>
        {act.error != null && <ErrorNotice error={act.error} />}
        <div className="flex justify-end border-t border-line pt-3">
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !!invalid} title={invalid ?? ""}>{act.busy ? "Starting…" : "Start free pilot"}</Button>
        </div>
      </form></Needs>
    </Card>
  );
}

/* ---------- One criterion: evidence, rule check, a person confirms ---------- */
function EvidenceDialog({ c, planId, onClose, onDone }: { c: PlanCriterion; planId: string; onClose: () => void; onDone: () => void }) {
  const [text, setText] = useState("");
  const [value, setValue] = useState("");
  const act = useAction();
  return (
    <Dialog open onClose={onClose} title="Add evidence" description={c.label}>
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        const ok = await act.run(() => addEvidence(planId, c.key, { text, value: value === "" ? null : Number(value) }));
        if (ok) { onClose(); onDone(); }
      }}>
        <Field label="What was found" hint={c.evidence_hint}>
          <Input required maxLength={500} value={text} onChange={(e) => setText(e.target.value)} placeholder="Line health report: 14 parts with no spare" />
        </Field>
        <Field label={`Value (${c.unit})`} hint="Compared with the target by a fixed rule. You still confirm.">
          <Input type="number" step="any" className="w-32 tabular-nums" value={value} onChange={(e) => setValue(e.target.value)} />
        </Field>
        {act.error != null && <ErrorNotice error={act.error} />}
        <div className="flex justify-end gap-2 border-t border-line pt-3">
          <Button className="min-h-11 md:min-h-0" onClick={onClose}>Cancel</Button>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !text.trim()}>{act.busy ? "Saving…" : "Add evidence"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function CriterionRow({ c, planId, canEdit, onChanged }: { c: PlanCriterion; planId: string; canEdit: boolean; onChanged: () => void }) {
  const [adding, setAdding] = useState(false);
  const act = useAction();
  const st = criterionState(c);
  const confirm = (met: boolean | null) => act.run(() => confirmCriterion(planId, c.key, met)).then((ok) => ok && onChanged());
  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 basis-72">
          <p className="text-sm font-medium text-ink">{c.label}</p>
          <p className="text-xs text-ink-muted">
            Target {targetLabel(c)} · found <span className="tabular-nums text-ink">{c.observed ?? "-"}</span>
            {c.confirmed_at && <> · confirmed by a person at the plant on {dateLabel(c.confirmed_at)}</>}
          </p>
        </div>
        <span title={st.hint}><Badge tone={st.tone}>{st.label}</Badge></span>
      </div>
      {c.evidence.length > 0 && (
        <ul className="space-y-1 border-l-2 border-line pl-3 text-xs text-ink-muted">
          {c.evidence.slice(-3).map((e, i) => <li key={i}>{e.text}{e.ref && <span className="ml-1 font-mono text-ink-faint">{e.ref}</span>}</li>)}
        </ul>
      )}
      {canEdit && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => setAdding(true)}>Add evidence</Button>
          {c.met === null ? (
            <>
              <Button size="sm" className="min-h-11 md:min-h-0" variant="primary" disabled={act.busy} onClick={() => confirm(true)}>Confirm met</Button>
              <Button size="sm" className="min-h-11 md:min-h-0" disabled={act.busy} onClick={() => confirm(false)}>Confirm not met</Button>
            </>
          ) : <Button size="sm" className="min-h-11 md:min-h-0" variant="ghost" disabled={act.busy} onClick={() => confirm(null)}>Undo confirmation</Button>}
        </div>
      )}
      {act.error != null && <ErrorNotice error={act.error} />}
      {adding && <EvidenceDialog c={c} planId={planId} onClose={() => setAdding(false)} onDone={onChanged} />}
    </li>
  );
}

function PilotCard({ d, clock, onChanged }: { d: PlanDetail; clock: PilotClock | null; onChanged: () => void }) {
  const act = useAction();
  const results = useLoad(() => getResults(d.plan.id), [d.plan.id]);
  const [note, setNote] = useState<string | null>(null);
  const active = d.plan.status === "active" && (clock?.clock_started ?? true);
  const pdf = (cobrand: boolean) => act.run(async () => setNote(`Saved ${await downloadResults(d.plan.id, cobrand)}`));
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-ink">Free pilot · {d.line_name ?? "line"}</h2>
            {clock && <Badge tone={clock.stage === "results" || clock.stage === "active" ? "success" : clock.stage === "it_review" ? "accent" : "neutral"}>{clock.stage_label}</Badge>}
          </div>
          {!clock && (
            <p className="mt-0.5 text-xs text-ink-muted">
              {dateLabel(d.plan.start_date)} to {dateLabel(d.plan.end_date)} · results for your budget holder on day 25 ({dateLabel(d.results_due)})
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button className="min-h-11 md:min-h-0" onClick={() => pdf(false)} disabled={act.busy}>Results PDF</Button>
          {d.referral && <Button className="min-h-11 md:min-h-0" onClick={() => pdf(true)} disabled={act.busy}>Copy for {d.referral.integrator}</Button>}
        </div>
      </div>
      {clock && <div className="border-b border-line px-4 py-3"><PilotStages clock={clock} /></div>}
      {results.data && <div className="border-b border-line"><ResultsPanel view={results.data} /></div>}
      {results.error != null && <div className="px-4 pt-3"><ErrorNotice error={results.error} /></div>}
      <h3 className="px-4 pt-3 text-sm font-semibold text-ink">Success criteria</h3>
      <div className="grid grid-cols-3 gap-2 px-4 pt-2">
        <Stat label="Criteria agreed" value={d.summary.total} />
        <Stat label="Confirmed" value={d.summary.confirmed} />
        <Stat label="Met" value={d.summary.met} tone={d.summary.all_met ? undefined : "accent"} />
      </div>
      <p className="px-4 pt-3 text-sm font-medium text-ink">{d.summary.headline}</p>
      <ul className="divide-y divide-line">{d.criteria.map((c) => <CriterionRow key={c.key} c={c} planId={d.plan.id} canEdit={active} onChanged={onChanged} />)}</ul>
      <div className="space-y-2 border-t border-line px-4 py-3">
        {note && <Notice tone="info">{note}</Notice>}
        {act.error != null && <ErrorNotice error={act.error} />}
        <p className="text-xs text-ink-muted">The rule check compares the evidence with the target; a person at the plant confirms each criterion. {READ_ONLY}</p>
      </div>
    </Card>
  );
}

/* ---------- Quotes and the order form ---------- */
function SignDialog({ q, onClose, onDone }: { q: Quote; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState("");
  const [date, setDate] = useState("");
  const act = useAction();
  const invalid = validateSign(name, date, q.issued_on);
  return (
    <Dialog open onClose={onClose} title={`Record the signed order form ${q.number}`}
      description="Enter who signed the order form and when. No payment is taken here; we invoice on your purchase-order terms.">
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        if (await act.run(() => signQuote(q.id, { signed_by_name: name, signed_on: date }))) { onClose(); onDone(); }
      }}>
        <Field label="Signed by"><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" /></Field>
        <Field label="Signed on"><Input required type="date" value={date} onChange={(e) => setDate(e.target.value)} /></Field>
        {act.error != null && <ErrorNotice error={act.error} />}
        <div className="flex justify-end gap-2 border-t border-line pt-3">
          <Button className="min-h-11 md:min-h-0" onClick={onClose}>Cancel</Button>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !!invalid} title={invalid ?? ""}>Record signature</Button>
        </div>
      </form>
    </Dialog>
  );
}

function QuoteRow({ q, onChanged }: { q: Quote; onChanged: () => void }) {
  const [signing, setSigning] = useState(false);
  const act = useAction();
  const st = quoteStatusBadge(q.status);
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
      <div className="min-w-0 flex-1 basis-64">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm text-ink">{q.number}</span>
          <Badge tone={st.tone}>{st.label}</Badge>
        </div>
        <p className="mt-0.5 text-xs text-ink-muted">
          {KIND_LABEL[q.kind]} · {q.lines} line{q.lines === 1 ? "" : "s"} · <span className="tabular-nums text-ink">{money(q.amount, q.currency)}</span> a year ·
          {" "}{dateLabel(q.start_date)} to {dateLabel(q.end_date)} · valid until {dateLabel(q.valid_until)}
          {q.signed_by_name && <> · signed by {q.signed_by_name} on {dateLabel(q.signed_on)}</>}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" className="min-h-11 md:min-h-0" disabled={act.busy} onClick={() => act.run(() => downloadQuote(q))}>Quote PDF</Button>
        <Button size="sm" className="min-h-11 md:min-h-0" disabled={act.busy} onClick={() => act.run(() => downloadOrderForm(q))}>Order form</Button>
        {q.status === "issued" && <Button size="sm" className="min-h-11 md:min-h-0" variant="primary" onClick={() => setSigning(true)}>Record signature</Button>}
      </div>
      {act.error != null && <div className="w-full"><ErrorNotice error={act.error} /></div>}
      {signing && <SignDialog q={q} onClose={() => setSigning(false)} onDone={onChanged} />}
    </li>
  );
}

function QuotesCard({ page, planId, clock, onChanged }: { page: PlantPlan; planId: string | null; clock: PilotClock | null; onChanged: () => void }) {
  const [kind, setKind] = useState<PaidKind | "">("");
  const [lines, setLines] = useState("");
  const [start, setStart] = useState("");
  const act = useAction();
  const n = Math.max(page.lines, 1);
  const prices = visiblePrices(page.prices, clock);
  const plantOffered = prices.some((p) => p.kind === "plant");
  return (
    <Card>
      <CardHeader title="Quote and order form" subtitle="Priced per line, per year. The start date defaults to your next budget year; a quote is valid 60 days." />
      <div className="grid gap-2 px-4 pt-3 sm:grid-cols-3">
        {prices.map((p) => (
          <div key={p.kind} className={cx("rounded-md border px-3 py-2", plantOffered && p.kind === page.recommended ? "border-accent" : "border-line")}>
            <p className="text-xs text-ink-muted">{KIND_LABEL[p.kind]}{p.kind !== "pilot" && ` · ${p.lines} line${p.lines === 1 ? "" : "s"}`}{plantOffered && p.kind === page.recommended && " · cheapest"}</p>
            <p className="text-lg font-semibold tabular-nums text-ink">{money(p.amount, p.currency)}<span className="text-xs font-normal text-ink-muted">{p.kind === "pilot" ? " for 30 days" : " a year"}</span></p>
            {p.cap_applied && <p className="text-xs text-ink-faint">Per line it would be {money(p.list_amount)}</p>}
          </div>
        ))}
        {!plantOffered && (
          <div className="rounded-md border border-dashed border-line-strong px-3 py-2">
            <p className="text-xs text-ink-muted">{KIND_LABEL.plant}</p>
            <p className="text-sm font-semibold text-ink">Plant pricing after your pilot</p>
            <p className="text-xs text-ink-faint">The quote from your results shows it next to the per-line price.</p>
          </div>
        )}
      </div>
      <p className="px-4 pt-2 text-xs text-ink-faint">{page.book.status_note}</p>
      {planId && (
        <form className="flex flex-wrap items-end gap-3 px-4 py-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await act.run(() => createQuote(planId, { kind: kind || (plantOffered ? null : "line"), lines: lines ? Number(lines) : null, start_date: start || null }))) onChanged();
        }}>
          <Field label="Plan">
            <Select value={kind} onChange={(e) => setKind(e.target.value as PaidKind | "")}>
              <option value="">{plantOffered ? "Cheapest for this plant" : "Per line"}</option>
              <option value="line">Per line</option>
              {plantOffered && <option value="plant">Whole plant</option>}
            </Select>
          </Field>
          <Field label="Lines">
            <Input type="number" min={1} max={n} className="w-24 tabular-nums" placeholder={String(n)} value={lines}
              onChange={(e) => setLines(e.target.value)} disabled={kind === "plant"} />
          </Field>
          <Field label="Start" hint="Next budget year when empty">
            <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </Field>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy}>{act.busy ? "Making…" : "Make quote"}</Button>
        </form>
      )}
      {act.error != null && <div className="px-4 pb-3"><ErrorNotice error={act.error} /></div>}
      {page.quotes.length > 0 ? (
        <ul className="divide-y divide-line border-t border-line">{page.quotes.map((q) => <QuoteRow key={q.id} q={q} onChanged={onChanged} />)}</ul>
      ) : <p className="border-t border-line px-4 py-3 text-sm text-ink-muted">No quotes yet. Make one from the pilot results when your budget holder asks.</p>}
    </Card>
  );
}

/* ---------- System integrator ---------- */
function IntegratorCard({ page, onChanged }: { page: PlantPlan; onChanged: () => void }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(page.referral?.integrator ?? "");
  const [code, setCode] = useState(page.referral?.code ?? "");
  const act = useAction();
  const invalid = validateReferral(name, code);
  return (
    <Card>
      <CardHeader title="Your system integrator"
        subtitle={page.referral ? <>Referred by <span className="font-medium text-ink">{page.referral.integrator}</span>. They get a co-branded copy of the pilot results and the line health report.</>
          : "If an integrator suggested Racklore, add them: they show on your plan and get a co-branded copy of the pilot results and the line health report."}
        actions={!editing && <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => setEditing(true)}>{page.referral ? "Change" : "Add integrator"}</Button>} />
      {editing && (
        <form className="flex flex-wrap items-end gap-3 px-4 py-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await act.run(() => setReferral(page.plant_id, { integrator: name, code: code || null }))) { setEditing(false); onChanged(); }
        }}>
          <Field label="Integrator company"><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Referral code" hint="Optional, from their link"><Input maxLength={40} className="font-mono" value={code} onChange={(e) => setCode(e.target.value)} /></Field>
          <Button className="min-h-11 md:min-h-0" type="submit" variant="primary" disabled={act.busy || !!invalid} title={invalid ?? ""}>Save</Button>
          {page.referral && <Button className="min-h-11 md:min-h-0" variant="ghost" disabled={act.busy} onClick={() => act.run(() => setReferral(page.plant_id, null)).then((ok) => { if (ok) { setEditing(false); setName(""); setCode(""); onChanged(); } })}>Remove</Button>}
          <Button className="min-h-11 md:min-h-0" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
        </form>
      )}
      {act.error != null && <div className="px-4 pb-3"><ErrorNotice error={act.error} /></div>}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm text-ink-muted">
        <a className={link} href={page.integrator_link} target="_blank" rel="noreferrer">Integrator program page</a>
        <CopyButton value={page.integrator_link} label="Copy link to send your integrator" />
        {page.referral_link && <span>Their referral link: <span className="font-mono text-xs text-ink">{page.referral_link}</span></span>}
      </div>
    </Card>
  );
}

/* ---------- Page ---------- */
function PlantPlanView({ plantId }: { plantId: string }) {
  const page = useLoad(() => getPlantPlan(plantId), [plantId]);
  const current = page.data?.current;
  const pilotId = current?.kind === "pilot" ? current.id : null;
  const pilot = useLoad(() => (pilotId ? getPlan(pilotId) : Promise.resolve(null)), [pilotId, page.data]);
  const review = useLoad<ItReviewAdmin | null>(() => (pilotId ? getItReview(pilotId) : Promise.resolve(null)), [pilotId, page.data]);
  const pricing = useLoad(() => getPricing(1), []);
  const reload = () => { page.reload(); pilot.reload(); review.reload(); };
  const clock = review.data?.clock ?? null;

  if (page.error != null) return <ErrorNotice error={page.error} />;
  if (!page.data) return <ListSkeleton rows={4} label="Loading plan" />;
  const p = page.data;
  const running = current && (current.status === "active" || current.status === "proposed");
  return (
    <div className="space-y-4">
      <FirstDayHint kind="stops" />
      <PriceStrip page={p} />
      {pilotId && pilot.data ? <PilotCard d={pilot.data} clock={clock} onChanged={reload} />
        : !running && pricing.data ? <StartPilot plantId={plantId} criteria={pricing.data.criteria} onDone={reload} />
        : running ? null : <ListSkeleton rows={2} label="Loading" />}
      {pilotId && review.data && <ItReviewCard planId={pilotId} data={review.data} onChanged={reload} />}
      {review.error != null && <ErrorNotice error={review.error} />}
      <QuotesCard page={p} planId={pilotId ?? current?.id ?? null} clock={clock} onChanged={reload} />
      <IntegratorCard key={p.referral?.integrator ?? "none"} page={p} onChanged={reload} />
      <p className="text-xs text-ink-muted">
        Security review: <a className={link} href={p.security_link} target="_blank" rel="noreferrer">security pack and what happens to your data if Racklore goes away</a>. {READ_ONLY}
      </p>
    </div>
  );
}

export function PlanView() {
  const plants = useLoad(listPlants, []);
  const [plantId, setPlantId] = useState("");
  const chosen = plantId || plants.data?.[0]?.id || "";
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Plan</h2>
          <p className="mt-0.5 text-sm text-ink-muted">Your pilot, its results and quotes for the plant. No payment is taken in the app.</p>
        </div>
        {(plants.data?.length ?? 0) > 1 && (
          <Field label="Plant">
            <Select value={chosen} onChange={(e) => setPlantId(e.target.value)}>
              {plants.data!.map((pl) => <option key={pl.id} value={pl.id}>{pl.name}</option>)}
            </Select>
          </Field>
        )}
      </div>
      {plants.error != null ? <ErrorNotice error={plants.error} />
        : !plants.data ? <ListSkeleton rows={4} label="Loading plants" />
        : !chosen ? <EmptyState title="No plant yet" body="Add a plant and a line first; the pilot runs on one line." />
        : <PlantPlanView key={chosen} plantId={chosen} />}
    </div>
  );
}
