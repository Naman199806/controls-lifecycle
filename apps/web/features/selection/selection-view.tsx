"use client";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Skeleton, Stat, StatusPill, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { readPrefill } from "@/features/parts/links";
import { PartAvailability } from "@/features/parts/part-availability";
import { cardLead, cardLifecycle, chipShowsLead, type CardLead, type CardLifecycle } from "@/features/parts/part-facts";
import { usePartAvailability } from "@/features/parts/use-part-availability";
import { getSelectionOptions, listSelectionPlants, matchParts, proposeRequirement } from "./api";
import {
  FIELDS, aiStatusText, derivedResponseMs, emptyForm, fieldLabel, formFromRequirement, isEmptyRequirement, isUrl,
  optionLabel, optionsFor, quotesByField, requirementFromForm, splitChecks, type FieldMeta, type RequirementForm,
} from "./logic";
import { DEMO_TEXT, scenarioFrom, specRequirement } from "./mock";
import type { Excluded, FieldProposal, PartResult, Requirement, RequirementProposal, SelectionOptions, SelectionResult, SpecCheck } from "./types";
import { PartChip } from "@/components/parts/part-chip";

type Phase<T> = { state: "idle" } | { state: "loading" } | { state: "error"; error: unknown } | { state: "done"; data: T };

/** /select: describe a sensor or part need, confirm the fields, and see the best three that meet the spec. */
export function SelectionView({ mock }: { mock?: string | null }) {
  const scenario = scenarioFrom(mock);
  const q = useSearchParams();
  const prefill = useMemo(() => readPrefill((k) => q.get(k)), [q]);
  const plants = useLoad(() => listSelectionPlants(scenario), [scenario]);
  const options = useLoad(() => getSelectionOptions(scenario), [scenario]);
  // null: not picked yet (first plant); "": no plant, catalog only.
  const [plantPicked, setPlantPicked] = useState<string | null>(null);
  // ?plant= from a deep link wins over the first plant, when it is one of the plants listed.
  const linked = prefill.plant && plants.data?.some((p) => p.id === prefill.plant) ? prefill.plant : null;
  const plantValue = plantPicked ?? linked ?? plants.data?.[0]?.id ?? "";
  const plantId = plantValue || null;

  const [text, setText] = useState(() => (prefill.catalog ? `Alternative to ${prefill.catalog}` : ""));
  const [proposal, setProposal] = useState<Phase<RequirementProposal>>({ state: "idle" });
  // ?catalog= prefills the fields from that part's spec sheet when it is on file (a person still checks them).
  const [form, setForm] = useState<RequirementForm>(() => {
    const spec = prefill.catalog ? specRequirement(prefill.catalog) : null;
    return spec ? formFromRequirement(spec) : emptyForm();
  });
  const [seenCatalog, setSeenCatalog] = useState(prefill.catalog);
  if (prefill.catalog !== seenCatalog) {   // a new ?catalog= while the page is open
    setSeenCatalog(prefill.catalog);
    if (prefill.catalog) {
      setText(`Alternative to ${prefill.catalog}`);
      const spec = specRequirement(prefill.catalog);
      if (spec) setForm(formFromRequirement(spec));
    }
  }
  const [result, setResult] = useState<Phase<SelectionResult>>(scenario === "loading" ? { state: "loading" } : { state: "idle" });

  const { requirement, errors } = useMemo(() => requirementFromForm(form), [form]);
  const quotes = quotesByField(proposal.state === "done" ? proposal.data : null);
  const canMatch = !isEmptyRequirement(requirement) && Object.keys(errors).length === 0;
  const derived = requirement.max_response_ms == null ? derivedResponseMs(requirement.object_speed_m_s, requirement.object_gap_mm) : null;

  async function read() {
    setProposal({ state: "loading" });
    try {
      const p = await proposeRequirement(text, scenario);
      setProposal({ state: "done", data: p });
      setForm(formFromRequirement(p.requirement));
    } catch (error) {
      setProposal({ state: "error", error });
    }
  }

  async function find(pid = plantId) {
    if (!canMatch) return;
    setResult({ state: "loading" });
    try {
      setResult({ state: "done", data: await matchParts(requirement, pid, scenario) });
    } catch (error) {
      setResult({ state: "error", error });
    }
  }

  function setField(name: keyof RequirementForm, value: string) {
    setForm((cur) => ({ ...cur, [name]: value }));
  }

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        title="Select a part"
        description="Describe what a sensor or part must do. AI turns it into fields you check; fixed rules then match spec sheets, preferring what is already on your shelf and on other machines."
        actions={
          <div className="w-full sm:w-64">
            <label htmlFor="select-plant" className="mb-1 block text-xs text-ink-muted">Prefer parts from</label>
            <Select id="select-plant" value={plantValue} disabled={!plants.data}
              onChange={(e) => { setPlantPicked(e.target.value); if (result.state === "done") void find(e.target.value || null); }}>
              {!plants.data && <option value="">Loading plants…</option>}
              {plants.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              {plants.data && <option value="">No plant (catalog only)</option>}
            </Select>
          </div>
        }
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,440px)_minmax(0,1fr)]">
        <div className="flex flex-col gap-4">
          {prefill.catalog && (
            <Card aria-labelledby="replacing-title">
              <CardHeader title={<span id="replacing-title">Finding an alternative to <PartChip catalog={prefill.catalog} plantId={plantId} noReserve /></span>}
                subtitle={`${prefill.from ? `From ${FROM_LABEL[prefill.from]}. ` : ""}What you have of it now. A rule verdict decides whether a replacement fits.`} />
              <div className="px-4 py-3">
                <PartAvailability catalogNumber={prefill.catalog} plantId={plantId} from="selection" hide={["alternative"]} />
              </div>
            </Card>
          )}
          <Card aria-labelledby="need-title">
            <CardHeader title={<span id="need-title">1. Describe the need</span>} subtitle="Plain words are fine: target, speed, gap, environment, wiring." />
            <div className="flex flex-col gap-3 px-4 py-3">
              <label htmlFor="need-text" className="sr-only">What the part must do</label>
              <textarea id="need-text" rows={4} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
                placeholder={`For example: ${DEMO_TEXT}`}
                className="w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/30" />
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" onClick={read} disabled={!text.trim() || proposal.state === "loading"}>
                  {proposal.state === "loading" ? "Reading…" : "Read requirement"}
                </Button>
                {!text && <Button variant="ghost" onClick={() => setText(DEMO_TEXT)}>Use the example</Button>}
              </div>
              {proposal.state === "error" && <ErrorNotice error={proposal.error} />}
              {proposal.state === "done" && <ProposalNote p={proposal.data} />}
            </div>
          </Card>

          <Card aria-labelledby="req-title">
            <CardHeader
              title={<span id="req-title">2. Check the requirement</span>}
              subtitle="Only filled fields are checked. Edit anything that is wrong."
              actions={proposal.state === "done" ? <Badge tone="accent">AI suggestion · needs review</Badge> : undefined}
            />
            <form className="px-4 py-3" onSubmit={(e) => { e.preventDefault(); void find(); }}>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {FIELDS.map((f) => (
                  <ReqField key={f.name} meta={f} value={form[f.name]} error={errors[f.name]} options={options.data}
                    quote={quoteFor(quotes[f.name], f.name, form)}
                    derived={f.name === "max_response_ms" && derived != null ? derived : null}
                    onChange={(v) => setField(f.name, v)} />
                ))}
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button type="submit" variant="primary" disabled={!canMatch || result.state === "loading"}>Find parts</Button>
                <Button type="button" variant="ghost" onClick={() => { setForm(emptyForm()); setResult({ state: "idle" }); }}>Clear fields</Button>
              </div>
            </form>
          </Card>
        </div>

        <Results phase={result} options={options.data} plantId={plantId} />
      </div>
    </div>
  );
}

/** The quote is shown only while the field still holds the proposed value. */
function quoteFor(q: FieldProposal | undefined, name: keyof RequirementForm, form: RequirementForm) {
  if (!q) return undefined;
  return formFromRequirement({ [name]: q.value } as Requirement)[name] === form[name] ? q : undefined;
}

function ProposalNote({ p }: { p: RequirementProposal }) {
  return (
    <div className="rounded-md bg-surface-sunken px-3 py-2 text-xs text-ink-muted">
      <p><span className="font-medium text-ink">{p.fields.length} field{p.fields.length === 1 ? "" : "s"} read.</span> {aiStatusText(p.ai_status)}. {p.note}</p>
      {p.dropped.length > 0 && (
        <ul className="mt-1 list-disc pl-4">
          {p.dropped.map((d, i) => <li key={`${d.name}-${i}`}>Left out {fieldLabel(d.name).toLowerCase()} ({d.value}): {d.reason}.</li>)}
        </ul>
      )}
    </div>
  );
}

function ReqField({ meta, value, error, options, quote, derived, onChange }: {
  meta: FieldMeta; value: string; error?: string; options: SelectionOptions | null;
  quote?: { quote: string; origin: "ai" | "rule" }; derived: number | null; onChange: (v: string) => void;
}) {
  const label = <>{meta.label}{meta.unit && <span className="text-ink-faint"> ({meta.unit})</span>}</>;
  const hint = error ? <span className="text-danger">{error}</span>
    : quote ? <span>From “<span className="text-ink">{quote.quote}</span>” · {quote.origin === "ai" ? "AI" : "keyword rule"}</span>
    : derived != null ? <span>Rule: {derived} ms from speed and gap</span>
    : meta.hint;
  return (
    <Field label={label} hint={hint}>
      {meta.kind === "select" ? (
        <Select value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={!!error}>
          <option value="">Any</option>
          {optionsFor(options, meta.options!).map((o) => <option key={o} value={o}>{optionLabel(o)}</option>)}
        </Select>
      ) : meta.kind === "bool" ? (
        <Select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Not required</option>
          <option value="yes">Required</option>
        </Select>
      ) : (
        <Input inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={!!error}
          placeholder={derived != null ? String(derived) : undefined} />
      )}
    </Field>
  );
}

const FROM_LABEL = { selection: "Select a part", troubleshoot: "Troubleshoot", retrofit: "Retrofit", cad: "CAD parts", proposal: "an improvement proposal",
  manual: "a manual's spare-parts list", device: "the device page", spares: "Spares" } as const;

function Results({ phase, options, plantId }: { phase: Phase<SelectionResult>; options: SelectionOptions | null; plantId: string | null }) {
  if (phase.state === "error") return <Card className="px-4 py-3"><ErrorNotice error={phase.error} /></Card>;
  if (phase.state === "idle") {
    return (
      <Card className="px-4 py-3">
        <EmptyState title="No search yet"
          body={`Describe the need or fill in the fields, then find parts. ${options ? `${options.part_count} spec sheets are on file${options.synthetic_catalog ? " (synthetic data)" : ""}.` : ""}`} />
      </Card>
    );
  }
  if (phase.state === "loading") {
    return (
      <div className="flex flex-col gap-4" aria-busy="true" aria-label="Matching parts">
        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[86px]" />)}</div>
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-48" />)}
      </div>
    );
  }
  const r = phase.data;
  return (
    <section aria-label="Results" className="flex flex-col gap-4">
      <div className="text-xs text-ink-muted">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Badge tone="neutral">Rule verdict</Badge>
          <span>Selection policy <span className="font-mono">{r.policy_version}</span> · spec data <span className="font-mono">{r.catalog_version}</span></span>
          {r.synthetic_catalog && <Badge tone="info">Synthetic spec data</Badge>}
        </p>
        <p className="mt-1">{r.note}</p>
        {r.derived.map((d) => <p key={d.field} className="mt-1"><span className="font-medium text-ink">Response time:</span> {d.text} <span className="text-ink-faint">Source: {d.source}</span></p>)}
      </div>

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Spec sheets checked" value={r.counts.checked} />
        <Stat label="Meet the spec" value={r.counts.meets_spec} tone={r.counts.meets_spec ? "accent" : undefined} />
        <Stat label="On your shelf" value={r.on_shelf.length} hint={r.plant_name ? r.plant_name : "No plant picked"} />
        <Stat label="Left out" value={r.counts.excluded} hint="A stated line failed" />
      </div>

      {r.best.length === 0 ? (
        <Card className="px-4 py-3">
          <EmptyState title="No part meets every stated line"
            body="Relax a line that is not essential (connector and mounting are never hard lines). The parts left out below show which line each one failed." />
        </Card>
      ) : (
        <ol className="flex flex-col gap-4">
          {r.best.map((p, i) => <li key={p.catalog_number}><BestCard p={p} rank={i + 1} plantId={r.plant_id ?? plantId} /></li>)}
        </ol>
      )}

      {r.others.length > 0 && <OthersCard parts={r.others} plantId={r.plant_id ?? plantId} />}
      {r.excluded.length > 0 && <ExcludedCard items={r.excluded} />}
    </section>
  );
}

/**
 * Brief 162: each fact once per card, from one source (features/parts/part-facts): one lifecycle chip ("Unconfirmed"
 * when only the datasheet speaks) and one lead time with its source on hover. With nothing on the shelf the part's
 * chip says the lead time ("0 on shelf · lead time 2 wk"), so the card does not repeat it; in stock, the Lead time
 * column says it. The availability line under the part keeps the stock and leaves both out.
 */
interface CardFacts { lifecycle: CardLifecycle; lead: CardLead | null; chipLead: boolean }

function useCardFacts(p: PartResult, plantId: string | null): CardFacts {
  const s = usePartAvailability(p.catalog_number, plantId);
  const item = s.state === "done" ? s.item : null;
  return { lifecycle: cardLifecycle(p, item), lead: cardLead(p, item), chipLead: chipShowsLead(item) };
}

/** The part's chip; when it carries the card's lead time, the lead time's source is on hover. */
function CardChip({ p, plantId, f }: { p: PartResult; plantId: string | null; f: CardFacts }) {
  const title = f.chipLead ? (f.lead?.title ?? "No lead time on record") : undefined;
  return <span title={title} data-chip-lead={f.chipLead ? "true" : "false"}><PartChip catalog={p.catalog_number} plantId={plantId} /></span>;
}

function LifecycleChip({ lc }: { lc: CardLifecycle }) {
  return (
    <span title={lc.title} data-lifecycle-confirmed={lc.confirmed ? "true" : "false"}>
      <span className="sr-only">Lifecycle: </span><StatusPill status={lc.status} label={lc.label} />
    </span>
  );
}

function LeadTime({ lead, chipLead }: { lead: CardLead | null; chipLead?: boolean }) {
  if (chipLead) return <span className="text-ink-muted">On the part&apos;s badge</span>;
  if (!lead) return <span className="text-ink-muted">Not known</span>;
  return <span title={lead.title} data-lead-time-days={lead.days} className="cursor-help underline decoration-dotted underline-offset-2">{lead.text}</span>;
}

function BestCard({ p, rank, plantId }: { p: PartResult; rank: number; plantId: string | null }) {
  const f = useCardFacts(p, plantId);
  const { lifecycle } = f;
  const { hard, soft } = splitChecks(p.checks);
  return (
    <Card aria-label={`Choice ${rank}: ${p.catalog_number}`}>
      <div className="flex flex-col gap-3 border-b border-line px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 gap-3">
          <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-surface-sunken text-sm font-semibold tabular-nums text-ink">{rank}</span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <CardChip p={p} plantId={plantId} f={f} />
              <LifecycleChip lc={lifecycle} />
              {p.installed_on.length > 0 && <Badge tone="neutral">Installed on {p.installed_on.join(", ")}</Badge>}
            </div>
            <p className="mt-0.5 text-sm text-ink">{p.manufacturer}</p>
            <p className="text-xs text-ink-muted">{p.description}</p>
          </div>
        </div>
        <dl className="flex shrink-0 gap-4 text-right text-xs">
          <div><dt className="text-ink-muted">Fit points</dt><dd className="text-base font-semibold tabular-nums text-ink">{p.score}<span className="text-xs font-normal text-ink-faint"> / {p.max_score}</span></dd></div>
          {!f.chipLead && <div><dt className="text-ink-muted">Lead time</dt><dd className="text-sm tabular-nums text-ink"><LeadTime lead={f.lead} /></dd></div>}
        </dl>
      </div>
      <div className="flex flex-col gap-3 px-4 py-3">
        <PartAvailability catalogNumber={p.catalog_number} plantId={plantId} from="selection" hideLifecycle hideLeadTime />
        <div className="text-sm">
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">Why</h3>
          <ul className="list-disc space-y-1 pl-5 text-ink">{p.why.map((w) => <li key={w}>{w}</li>)}</ul>
          {p.flags.length > 0 && (
            <ul className="mt-2 space-y-1 text-xs text-ink-muted">{p.flags.map((f) => <li key={f}>⚠ {f}</li>)}</ul>
          )}
          <p className="mt-2 text-xs text-ink-faint">
            {lifecycle.confirmed ? "Lifecycle from a confirmed record" : "Lifecycle not confirmed yet (datasheet only)"} · <SourceLink href={p.source} label="Datasheet" />
          </p>
        </div>
        <details open={rank === 1} className="group">
          <summary className="flex h-10 cursor-pointer list-none items-center text-sm font-medium text-accent-strong hover:text-ink md:h-8 [&::-webkit-details-marker]:hidden">
            <span className="group-open:hidden">Show spec fit ({hard.length + soft.length} lines)</span>
            <span className="hidden group-open:inline">Hide spec fit</span>
          </summary>
          <SpecTable checks={[...hard, ...soft]} id={p.catalog_number} />
        </details>
      </div>
    </Card>
  );
}

function SpecTable({ checks, id }: { checks: SpecCheck[]; id: string }) {
  return (
    <div>
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted" id={`fit-${id}`}>Spec fit</h3>
      <div className="hidden md:block">
        <Table aria-labelledby={`fit-${id}`}>
          <thead><tr><Th>Line</Th><Th>Needed</Th><Th>Part</Th><Th className="text-right">Result</Th><Th><span className="sr-only">Source</span></Th></tr></thead>
          <tbody>
            {checks.map((c, i) => (
              <tr key={`${c.field}-${i}`}>
                <Td className="whitespace-nowrap">{c.label}{c.kind === "hard" && <span className="ml-1 text-[11px] uppercase text-ink-faint">must</span>}</Td>
                <Td className="text-ink-muted">{c.required}</Td>
                <Td>{c.actual}</Td>
                <Td className="whitespace-nowrap text-right"><CheckResult c={c} /></Td>
                <Td className="text-right"><SourceLink href={c.source} label="Source" /></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-1.5 md:hidden">
        {checks.map((c, i) => (
          <li key={`${c.field}-${i}`} className="rounded-md bg-surface-sunken px-3 py-2 text-sm">
            <div className="flex items-center justify-between gap-2"><span className="font-medium text-ink">{c.label}</span><CheckResult c={c} /></div>
            <div className="text-xs text-ink-muted">Needed {c.required} · part {c.actual} · <SourceLink href={c.source} label="Source" /></div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CheckResult({ c }: { c: SpecCheck }) {
  if (c.kind === "hard") {
    return <span className={cx("text-xs font-medium", c.passed ? "text-success" : "text-danger")}>{c.passed ? "✓ Meets" : "✕ Fails"}</span>;
  }
  return <span className={cx("text-xs tabular-nums", c.points ? "text-ink" : "text-ink-faint")}>+{c.points} of {c.max_points}</span>;
}

function SourceLink({ href, label }: { href: string; label: string }) {
  if (!isUrl(href)) return <span className="text-xs text-ink-faint" title={href}>{href}</span>;
  return (
    <a href={href} target="_blank" rel="noreferrer" className="text-xs text-accent-strong underline underline-offset-2 hover:text-ink">
      {label}<span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

function OthersCard({ parts, plantId }: { parts: PartResult[]; plantId: string | null }) {
  return (
    <Card aria-labelledby="others-title">
      <CardHeader title={<span id="others-title">Also meet the spec</span>} subtitle="Ranked below the best three." />
      <div className="px-4 py-3">
        <div className="hidden md:block">
          <Table>
            <thead><tr><Th>Part</Th><Th>Lifecycle</Th><Th className="text-right">On the shelf</Th><Th>Lead time</Th><Th className="text-right">Fit points</Th></tr></thead>
            <tbody>
              {parts.map((p) => <OtherRow key={p.catalog_number} p={p} plantId={plantId} />)}
            </tbody>
          </Table>
        </div>
        <ul className="space-y-2 md:hidden">
          {parts.map((p) => <OtherItem key={p.catalog_number} p={p} plantId={plantId} />)}
        </ul>
      </div>
    </Card>
  );
}

function OtherRow({ p, plantId }: { p: PartResult; plantId: string | null }) {
  const f = useCardFacts(p, plantId);
  return (
    <tr>
      <Td><CardChip p={p} plantId={plantId} f={f} /><div className="text-xs text-ink-muted">{p.manufacturer}</div>
        <div className="mt-1.5"><PartAvailability catalogNumber={p.catalog_number} plantId={plantId} from="selection" hideLifecycle hideLeadTime /></div></Td>
      <Td><LifecycleChip lc={f.lifecycle} /></Td>
      <Td className="text-right tabular-nums">{p.on_shelf_qty}</Td>
      <Td className="text-sm"><LeadTime lead={f.lead} chipLead={f.chipLead} /></Td>
      <Td className="text-right tabular-nums">{p.score} / {p.max_score}</Td>
    </tr>
  );
}

function OtherItem({ p, plantId }: { p: PartResult; plantId: string | null }) {
  const f = useCardFacts(p, plantId);
  return (
    <li className="rounded-md border border-line px-3 py-2">
      <div className="flex items-center justify-between gap-2"><CardChip p={p} plantId={plantId} f={f} /><LifecycleChip lc={f.lifecycle} /></div>
      <div className="text-xs text-ink-muted">{p.manufacturer}{!f.chipLead && <> · lead time <LeadTime lead={f.lead} /></>} · {p.score} / {p.max_score} points</div>
      <div className="mt-1.5"><PartAvailability catalogNumber={p.catalog_number} plantId={plantId} from="selection" hideLifecycle hideLeadTime /></div>
    </li>
  );
}

function ExcludedCard({ items }: { items: Excluded[] }) {
  return (
    <Card>
      <details>
        <summary className="cursor-pointer list-none px-4 py-3 text-sm font-semibold text-ink [&::-webkit-details-marker]:hidden">
          Left out ({items.length}) <span className="font-normal text-ink-muted">· which stated line each one failed</span>
        </summary>
        <ul className="divide-y divide-line border-t border-line">
          {items.map((e) => (
            <li key={e.catalog_number} className="flex flex-col gap-1 px-4 py-2 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <PartChip catalog={e.catalog_number} />
                  <span className="text-xs text-ink-muted">{e.manufacturer}</span>
                  {e.on_shelf_qty > 0 && <Badge tone="neutral">{e.on_shelf_qty} on your shelf</Badge>}
                </div>
                <ul className="mt-0.5 text-xs text-ink-muted">
                  {e.failed.map((c, i) => (
                    <li key={`${c.field}-${i}`}>
                      <span className="text-danger">✕</span> {c.label}: needed {c.required}, part {c.actual}
                      {c.field === "lifecycle" && e.lifecycle_from === "plant record" && " (your plant's confirmed record)"} · <SourceLink href={c.source} label="Source" />
                    </li>
                  ))}
                </ul>
              </div>
              <StatusPill status={e.lifecycle_status} />
            </li>
          ))}
        </ul>
      </details>
    </Card>
  );
}
