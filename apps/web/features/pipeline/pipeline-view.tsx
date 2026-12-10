"use client";
/** Admin › Pipeline (brief 142): who was contacted, what was said and what comes next, from first contact to an
 *  approved case study. Stages after "conversation held" come from the linked letter, pilot and case study, and the
 *  deck counts come only from those records. Racklore never emails or messages anyone. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import {
  createProspect, deleteProspect, draftMessage, exportCsv, getOptions, getSummary, importCsv, listProspects, parkProspect,
  setLinks, setStage, unparkProspect, updateProspect,
} from "./api";
import {
  KIND_LABEL, STAGE_LABEL, STAGE_ORDER, STAGE_TONE, dateLabel, deckText, draftFrom, dueLabel, emptyDraft, groupByStage,
  matches, nextStep, personLabel, placeLabel,
} from "./logic";
import { ProspectForm, TEXTAREA } from "./prospect-form";
import type { LinkOption, OutreachDraft, PipelineImport, PipelineOptions, PipelineSummary, Prospect, Stage } from "./types";

async function copyText(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}

function Deck({ s }: { s: PipelineSummary }) {
  const [copied, setCopied] = useState(false);
  const c = s.counts;
  return (
    <Card>
      <CardHeader title="For the deck" subtitle="Counted from the linked letters, pilots and case studies, never typed."
        actions={<Button size="sm" variant="primary" onClick={() => void copyText(s.deck_text).then((ok) => { setCopied(ok); setTimeout(() => setCopied(false), 1500); })}>
          {copied ? "Copied" : "Copy for the deck"}</Button>} />
      <div className="grid grid-cols-2 gap-3 px-4 py-3 sm:grid-cols-3 lg:grid-cols-5">
        <Stat label="Conversations held" value={c.conversations_held} />
        <Stat label="LOIs sent" value={c.lois_sent} />
        <Stat label="LOIs signed" value={c.lois_signed} tone={c.lois_signed ? "accent" : undefined} />
        <Stat label="Pilots live" value={c.pilots_live} hint={c.pilots_completed ? `${c.pilots_completed} completed` : undefined} />
        <Stat label="Case studies approved" value={c.case_studies_approved} />
      </div>
      <pre className="mx-4 mb-3 whitespace-pre-wrap rounded-md bg-surface-sunken px-3 py-2 font-sans text-sm text-ink" aria-label="Deck lines">{deckText(s.deck_lines)}</pre>
    </Card>
  );
}

function Due({ s, selected, onOpen }: { s: PipelineSummary; selected: string | null; onOpen: (id: string) => void }) {
  return (
    <Card>
      <CardHeader title="Due this week" subtitle={s.due.length ? "Next actions in the next 7 days, overdue first." : undefined} />
      {s.due.length === 0
        ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing due in the next 7 days. Add a next action to a prospect to see it here.</p>
        : (
          <ul className="divide-y divide-line">
            {s.due.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                <span className="min-w-0 text-sm text-ink">
                  <span className="font-medium">{p.next_action}</span>
                  <span className="text-ink-muted"> · {p.organisation}{p.person_name ? `, ${p.person_name}` : ""}</span>
                </span>
                <span className="flex items-center gap-2">
                  <span className={p.overdue ? "text-xs font-medium text-danger" : "text-xs text-ink-muted"}>{dueLabel(p.next_action_on, s.today)}</span>
                  <Button size="sm" onClick={() => onOpen(p.id)} disabled={p.id === selected}>{p.id === selected ? "Open below" : "Open"}</Button>
                </span>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

function ProspectList({ items, selected, today, onOpen }: { items: Prospect[]; selected: string | null; today: string; onOpen: (id: string) => void }) {
  return (
    <div className="space-y-4">
      {groupByStage(items).map((g) => (
        <Card key={g.stage}>
          <CardHeader title={<span className="flex items-center gap-2">{STAGE_LABEL[g.stage]} <Badge>{g.items.length}</Badge></span>} />
          <div className="hidden md:block">
            <Table>
              <thead><tr><Th>Organisation</Th><Th>Person</Th><Th>Next action</Th><Th><span className="sr-only">Open</span></Th></tr></thead>
              <tbody>
                {g.items.map((p) => (
                  <tr key={p.id} className={p.id === selected ? "bg-accent-soft/40" : undefined}>
                    <Td><div className="font-medium text-ink">{p.organisation}</div><div className="text-xs text-ink-muted">{[KIND_LABEL[p.kind], placeLabel(p)].filter(Boolean).join(" · ")}</div></Td>
                    <Td><div>{p.person_name ?? <span className="text-ink-faint">No person yet</span>}</div><div className="text-xs text-ink-muted">{p.person_role}</div></Td>
                    <Td>
                      {p.stage === "not_now"
                        ? <span className="text-ink-muted">{p.not_now_reason}</span>
                        : <><div>{p.next_action ?? <span className="text-ink-faint">None set</span>}</div>
                          {p.next_action_on && <div className={p.overdue ? "text-xs font-medium text-danger" : "text-xs text-ink-muted"}>{dueLabel(p.next_action_on, today)}</div>}</>}
                    </Td>
                    <Td className="text-right"><Button size="sm" onClick={() => onOpen(p.id)} disabled={p.id === selected} aria-label={p.id === selected ? `${p.organisation} is open` : `Open ${p.organisation}`}>{p.id === selected ? "Opened" : "Open"}</Button></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <ul className="divide-y divide-line md:hidden">
            {g.items.map((p) => (
              <li key={p.id}>
                <button type="button" onClick={() => onOpen(p.id)} disabled={p.id === selected} aria-current={p.id === selected ? "true" : undefined}
                  className="flex min-h-[56px] w-full items-start justify-between gap-3 px-4 py-3 text-left focus-visible:outline-2 focus-visible:outline-accent">
                  <span className="min-w-0">
                    <span className="block font-medium text-ink">{p.organisation}</span>
                    <span className="block text-xs text-ink-muted">{[personLabel(p), placeLabel(p)].filter(Boolean).join(" · ") || KIND_LABEL[p.kind]}</span>
                    {p.stage !== "not_now" && p.next_action && <span className="mt-0.5 block text-xs text-ink">{p.next_action}</span>}
                  </span>
                  {p.next_action_on && p.stage !== "not_now" && (
                    <span className={p.overdue ? "shrink-0 text-xs font-medium text-danger" : "shrink-0 text-xs text-ink-muted"}>{dueLabel(p.next_action_on, today)}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}

function LinkRow({ label, current, currentLabel, options, onChange, busy, hint, href }: {
  label: string; current: string | null; currentLabel: string | null; options: LinkOption[]; busy: boolean; hint: string; href: string;
  onChange: (id: string | null) => void;
}) {
  const free = options.filter((o) => !o.linked_to || o.id === current);
  return (
    <div className="space-y-1">
      <Field label={label} hint={current ? currentLabel ?? undefined : hint}>
        <Select value={current ?? ""} disabled={busy} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Not linked</option>
          {current && !free.some((o) => o.id === current) && <option value={current}>{currentLabel ?? current}</option>}
          {free.map((o) => <option key={o.id} value={o.id}>{o.label} · {o.status}</option>)}
        </Select>
      </Field>
      <a className="text-xs text-accent-strong underline-offset-2 hover:underline" href={href}>Open {label.toLowerCase()} page</a>
    </div>
  );
}

function DraftBox({ d }: { d: OutreachDraft }) {
  const [copied, setCopied] = useState(false);
  if (d.status !== "ok") return <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">{d.message}</p>;
  const text = d.subject ? `Subject: ${d.subject}\n\n${d.body}` : d.body;
  return (
    <div className="space-y-2 rounded-md border border-line bg-surface-sunken p-3">
      <p className="rounded bg-info-soft px-1.5 py-0.5 text-xs font-medium text-info">{d.label}</p>
      <label className="block">
        <span className="sr-only">Draft message</span>
        <textarea readOnly className={TEXTAREA} rows={8} value={text} />
      </label>
      <Button size="sm" onClick={() => void copyText(text).then((ok) => { setCopied(ok); setTimeout(() => setCopied(false), 1500); })}>{copied ? "Copied" : "Copy draft"}</Button>
    </div>
  );
}

function Detail({ p, options, today, onChanged, onEdit, onDeleted }: {
  p: Prospect; options: PipelineOptions; today: string; onChanged: (p: Prospect) => void; onEdit: () => void; onDeleted: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [parking, setParking] = useState(false);
  const [reason, setReason] = useState("");
  const [draft, setDraft] = useState<OutreachDraft | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function run(fn: () => Promise<Prospect | void>) {
    setBusy(true);
    setError(null);
    try { const x = await fn(); if (x) onChanged(x); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const l = p.links;
  return (
    <Card>
      <CardHeader title={p.organisation} subtitle={[KIND_LABEL[p.kind], personLabel(p), placeLabel(p)].filter(Boolean).join(" · ")}
        actions={<Badge tone={STAGE_TONE[p.stage]}>{STAGE_LABEL[p.stage]}</Badge>} />
      <div className="space-y-4 px-4 py-3">
        <p className="text-sm text-ink-muted">{nextStep(p)}{p.stage_from_record && " Set by the linked record."}</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          {p.source && <><dt className="text-ink-muted">Source</dt><dd className="min-w-0 break-words">{p.source}</dd></>}
          {p.conversation_on && <><dt className="text-ink-muted">Conversation</dt><dd>{dateLabel(p.conversation_on)}</dd></>}
          <dt className="text-ink-muted">Next action</dt>
          <dd className={p.overdue ? "font-medium text-danger" : undefined}>{p.next_action ? `${p.next_action}${p.next_action_on ? ` · ${dueLabel(p.next_action_on, today)}` : ""}` : "None set"}</dd>
          {p.not_now_reason && <><dt className="text-ink-muted">Not now</dt><dd className="min-w-0 break-words">{p.not_now_reason} ({dateLabel(p.not_now_on)})</dd></>}
        </dl>
        {p.notes && <p className="whitespace-pre-wrap rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink">{p.notes}</p>}

        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={onEdit} disabled={busy}>Edit</Button>
          {p.hand_stage === "contacted" && <Button size="sm" variant="primary" disabled={busy} onClick={() => void run(() => setStage(p.id, "conversation_held"))}>Record conversation held</Button>}
          {p.hand_stage === "conversation_held" && !p.stage_from_record && <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => setStage(p.id, "contacted"))}>Back to contacted</Button>}
          {p.not_now_reason
            ? <Button size="sm" disabled={busy} onClick={() => void run(() => unparkProspect(p.id))}>Back in the pipeline</Button>
            : <Button size="sm" disabled={busy} onClick={() => setParking(true)}>Not now</Button>}
        </div>

        {parking && (
          <form className="grid grid-cols-1 items-end gap-3 rounded-md border border-line p-3 sm:grid-cols-[1fr_auto]"
            onSubmit={(e) => { e.preventDefault(); if (reason.trim()) void run(async () => { const x = await parkProspect(p.id, reason.trim()); setParking(false); setReason(""); return x; }); }}>
            <Field label="Why not now" hint="For example: budget frozen until the next fiscal year">
              <Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
            </Field>
            <Button type="submit" variant="primary" disabled={busy || !reason.trim()}>Save</Button>
          </form>
        )}

        <section className="space-y-3 border-t border-line pt-3">
          <h3 className="text-sm font-semibold text-ink">Linked records</h3>
          <p className="text-xs text-ink-muted">The stage moves on by itself when the letter is sent or signed, the pilot clock starts, or the plant approves the case study.</p>
          <LinkRow label="Letter of intent" current={l.loi_id} currentLabel={l.loi_label ? `${l.loi_label} · ${l.loi_status}` : null} options={options.lois} busy={busy}
            hint="Prepare it on the Design partners page" href="/admin/design-partners" onChange={(id) => void run(() => setLinks(p.id, { loi_id: id }))} />
          <LinkRow label="Pilot plan" current={l.plan_id} currentLabel={l.plan_label ? `${l.plan_label} · ${l.plan_status}` : null} options={options.plans} busy={busy}
            hint="Set up when the plant starts its pilot" href="/settings/plan" onChange={(id) => void run(() => setLinks(p.id, { plan_id: id }))} />
          <LinkRow label="Case study" current={l.case_study_from_plan ? null : l.case_study_id}
            currentLabel={l.case_study_label ? `${l.case_study_label} · ${l.case_study_status}` : null} options={options.case_studies} busy={busy}
            hint={l.case_study_from_plan && l.case_study_label ? `Found through the pilot: ${l.case_study_label} · ${l.case_study_status}` : "Built after the pilot ends"}
            href="/settings/case-studies" onChange={(id) => void run(() => setLinks(p.id, { case_study_id: id }))} />
        </section>

        <section className="space-y-2 border-t border-line pt-3">
          <h3 className="text-sm font-semibold text-ink">First message</h3>
          <p className="text-xs text-ink-muted">An AI draft from this record only, for you to read, edit and send yourself. Racklore never sends it.</p>
          <Button size="sm" disabled={busy} onClick={() => void run(async () => { setDraft(await draftMessage(p)); })}>{draft ? "Draft again" : "Draft a first message"}</Button>
          {draft && <DraftBox d={draft} />}
        </section>

        <div className="border-t border-line pt-3">
          {confirmDelete
            ? <div className="flex flex-wrap items-center gap-2 text-sm">
                <span>Remove {p.organisation} from the pipeline? The linked records stay.</span>
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void run(async () => { await deleteProspect(p.id); onDeleted(p.id); })}>Remove</Button>
                <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>Keep</Button>
              </div>
            : <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(true)}>Remove from pipeline</Button>}
        </div>
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}

function ImportPanel({ columns, onDone, onCancel }: { columns: string[]; onDone: (r: PipelineImport) => void; onCancel: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<PipelineImport | null>(null);
  return (
    <Card>
      <CardHeader title="Import from a spreadsheet" subtitle="Save the sheet as CSV. Organisation and type are required; rows already in the pipeline are skipped." />
      <form className="space-y-3 px-4 py-3" onSubmit={(e) => {
        e.preventDefault();
        setBusy(true); setError(null);
        importCsv(text).then((r) => { setResult(r); onDone(r); }, setError).finally(() => setBusy(false));
      }}>
        <p className="text-xs text-ink-muted">Columns: <span className="font-mono">{columns.join(", ")}</span></p>
        <Field label="CSV file">
          <Input type="file" accept=".csv,text/csv" onChange={(e) => { const f = e.target.files?.[0]; if (f) void f.text().then(setText); }} />
        </Field>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-ink">Or paste the rows</span>
          <textarea className={`${TEXTAREA} font-mono`} rows={5} value={text} onChange={(e) => setText(e.target.value)} maxLength={1_000_000} />
        </label>
        {result && (
          <div className="space-y-1 text-sm" role="status">
            <p className="font-medium text-ink">{result.created} added{result.skipped.length ? `, ${result.skipped.length} skipped` : ""}.</p>
            {[...result.skipped.map((s) => ({ ...s, kind: "Skipped" })), ...result.notes.map((s) => ({ ...s, kind: "Note" }))].map((s) => (
              <p key={`${s.kind}-${s.line}`} className="text-ink-muted">{s.kind}, line {s.line}: {s.reason}</p>
            ))}
          </div>
        )}
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={busy || !text.trim()}>Import</Button>
          <Button type="button" variant="ghost" onClick={onCancel}>Close</Button>
        </div>
      </form>
    </Card>
  );
}

export function PipelineView() {
  const opts = useLoad(getOptions, []);
  const list = useLoad(listProspects, []);
  const sum = useLoad(getSummary, []);
  const [selected, setSelected] = useState<string | null>(null);
  const [mode, setMode] = useState<"none" | "new" | "edit" | "import">("none");
  const [local, setLocal] = useState<Record<string, Prospect>>({});
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [stage, setStageFilter] = useState<Stage | "all">("all");
  const [exportError, setExportError] = useState<unknown>(null);
  const base = (list.data ?? []).map((x) => local[x.id] ?? x);
  const extra = Object.values(local).filter((x) => !(list.data ?? []).some((y) => y.id === x.id));
  const all = [...base, ...extra].filter((x) => !removed.has(x.id));
  const shown = all.filter((x) => matches(x, query, stage));
  const current = all.find((x) => x.id === selected) ?? null;
  const today = sum.data?.today ?? "";  // the API's today; labels wait for it
  const error = opts.error ?? list.error ?? sum.error;

  function changed(x: Prospect) {
    setLocal((m) => ({ ...m, [x.id]: x }));
    setSelected(x.id);
    sum.reload();
    opts.reload();
  }

  function open(id: string) {
    setSelected(id);
    setMode("none");
    if (typeof window !== "undefined") document.getElementById("prospect-detail")?.scrollIntoView({ block: "start" });
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <PageHeader eyebrow="Admin · platform admins only" title="Pipeline"
        description="Every plant, manufacturing group, integrator and investor intro you have talked to, from first contact to an approved case study. Racklore never emails or messages anyone."
        actions={<div className="flex flex-wrap gap-2">
          <Button onClick={() => { setMode("import"); setSelected(null); }} disabled={!opts.data}>Import CSV</Button>
          <Button onClick={() => { setExportError(null); exportCsv().catch(setExportError); }}>Export CSV</Button>
          <Button variant="primary" onClick={() => { setMode("new"); setSelected(null); }}>Add prospect</Button>
        </div>} />
      {!API_CONFIGURED && <p className="text-xs text-ink-faint">Sample data: fictional organisations. Connect the app to the API to work with your real pipeline.</p>}
      {error != null && <ErrorNotice error={error} />}
      {exportError != null && <ErrorNotice error={exportError} />}

      {sum.data ? <Deck s={sum.data} /> : !sum.error && <div className="h-40 animate-pulse rounded-lg bg-surface-sunken" aria-hidden />}
      {sum.data && <Due s={sum.data} selected={selected} onOpen={open} />}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <div className="min-w-0 space-y-4">
          {all.length > 0 && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_14rem]">
              <Field label="Search"><Input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Organisation, person, city, notes" /></Field>
              <Field label="Stage">
                <Select value={stage} onChange={(e) => setStageFilter(e.target.value as Stage | "all")}>
                  <option value="all">All stages</option>
                  {STAGE_ORDER.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}
                </Select>
              </Field>
            </div>
          )}
          {!list.data && !list.error && <SkeletonRows rows={6} label="Loading the pipeline" />}
          {list.data && all.length === 0 && mode === "none" && (
            <EmptyState title="No prospects yet" body="Add the plants, manufacturing groups and integrators you are talking to, or import the list from a spreadsheet."
              action={<Button variant="primary" onClick={() => setMode("new")}>Add prospect</Button>} />
          )}
          {all.length > 0 && shown.length === 0 && <EmptyState title="Nothing matches" body="Clear the search or choose all stages." />}
          {shown.length > 0 && <ProspectList items={shown} selected={selected} today={today} onOpen={open} />}
        </div>
        <div id="prospect-detail" className="min-w-0 scroll-mt-4 space-y-4">
          {mode === "new" && (
            <ProspectForm initial={emptyDraft()} title="Add prospect" submitLabel="Add" onCancel={() => setMode("none")}
              onSubmit={async (body) => { const x = await createProspect(body); setMode("none"); changed(x); }} />
          )}
          {mode === "edit" && current && (
            <ProspectForm key={current.id} initial={draftFrom(current)} title="Edit prospect" submitLabel="Save changes" onCancel={() => setMode("none")}
              onSubmit={async (body) => { const x = await updateProspect(current.id, body); setMode("none"); changed(x); }} />
          )}
          {mode === "import" && opts.data && (
            <ImportPanel columns={opts.data.csv_columns} onCancel={() => setMode("none")}
              onDone={(r) => { setLocal((m) => ({ ...m, ...Object.fromEntries(r.items.map((x) => [x.id, x])) })); sum.reload(); }} />
          )}
          {mode === "none" && current && opts.data && (
            <Detail key={`${current.id}-${current.stage}-${current.updated_at}`} p={current} options={opts.data} today={today} onChanged={changed}
              onEdit={() => setMode("edit")} onDeleted={(id) => { setRemoved((s) => new Set(s).add(id)); setSelected(null); sum.reload(); opts.reload(); }} />
          )}
          {mode === "none" && !current && all.length > 0 && (
            <div className="hidden rounded-lg border border-dashed border-line-strong px-4 py-8 text-center text-sm text-ink-muted xl:block">
              Open a prospect to record the conversation, link its letter, pilot and case study, or draft a first message.
            </div>
          )}
          <p className="text-xs text-ink-faint">Letters of intent live on <ButtonLink href="/admin/design-partners" variant="ghost" size="sm">Design partners</ButtonLink></p>
        </div>
      </div>
    </div>
  );
}
