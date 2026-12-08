"use client";
/**
 * /machines/[id]/changes: PLC program versions of one machine, what changed, and faults before/after (brief 97).
 * Fixed rules decide: the diff comes from the two exported files (parser.formats.logic_diff) and "fault rate rose
 * after version X" is rule PLC-CHANGE-FR-1 (counts in equal windows). The AI summary is labelled and only rewords
 * the diff. Read-only: nothing here connects to or changes the PLC.
 */
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Skeleton, Stat, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { attachChange, getDiff, getTimeline, importVersion, listVersions, setNote, summarise } from "./api";
import {
  AI_LABEL, CATEGORY_LABEL, CHANGE_LABEL, CHANGE_TONE, RATE_LABEL, RATE_TONE, SOURCE_LABEL, countsLine, dailyCounts,
  diffTitle, fieldLabel, groupRungs, incidentHref, noiseLine, pct, rateText, shortHash, sortTags, uploadProblem,
  versionNumbers,
} from "./logic";
import { scenarioFrom, type MockScenario } from "./mock";
import type { AttachResult, DiffSummary, ImportResult, PlcDiff, PlcVersion, RungChange, Timeline } from "./types";

const enc = encodeURIComponent;
type Phase<T> = { state: "idle" } | { state: "loading" } | { state: "error"; error: unknown } | { state: "done"; data: T };

const when = (ts: string) => new Date(ts).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const day = (ts: string) => new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** Machine sub-navigation. Brief 90's shared MachineTabs replaces this after merge (integration note). */
function MachineTabs({ machineId }: { machineId: string }) {
  const tab = "inline-flex h-10 items-center whitespace-nowrap border-b-2 px-3 text-sm font-medium md:h-9";
  const other = cx(tab, "border-transparent text-ink-muted hover:text-ink");
  return (
    <nav aria-label="Machine sections" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      <Link href={`/machines/${enc(machineId)}`} className={other}>Overview</Link>
      <Link href={`/machines/${enc(machineId)}/troubleshoot`} className={other}>Troubleshoot</Link>
      <Link href={`/machines/${enc(machineId)}/fault-trace`} className={other}>PLC logic</Link>
      <Link href={`/machines/${enc(machineId)}/changes`} aria-current="page" className={cx(tab, "border-accent text-ink")}>PLC changes</Link>
      <Link href={`/machines/${enc(machineId)}/manuals`} className={other}>Manuals</Link>
    </nav>
  );
}

/* ---------- import ---------- */

function ImportCard({ machineId, onDone }: { machineId: string; onDone: (r: ImportResult) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [note, setNoteText] = useState("");
  const [touched, setTouched] = useState(false);
  const [phase, setPhase] = useState<Phase<ImportResult>>({ state: "idle" });
  const problem = uploadProblem(file);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (problem || !file) return;
    setPhase({ state: "loading" });
    try {
      const r = await importVersion(machineId, file, note);
      setPhase({ state: "done", data: r });
      onDone(r);
    } catch (error) { setPhase({ state: "error", error }); }
  }

  return (
    <Card>
      <CardHeader title="Import a program version"
        subtitle="Upload the controller's L5X export after a change. The same file twice is one version." />
      <form onSubmit={submit} className="grid gap-3 px-4 pb-4 md:grid-cols-[1fr_1fr_auto] md:items-end">
        <Field label="L5X export" hint={touched && problem ? undefined : "Studio 5000: File > Save As > L5X"}>
          <Input type="file" accept=".L5X,.l5x" aria-invalid={touched && !!problem}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="pt-1.5" />
        </Field>
        <Field label="Note (optional)" hint="What changed and why, for whoever reads this later">
          <Input value={note} maxLength={1000} onChange={(e) => setNoteText(e.target.value)}
            placeholder="Shortened jam timer after Tuesday's stops" />
        </Field>
        <Button type="submit" variant="primary" disabled={phase.state === "loading"}>
          {phase.state === "loading" ? "Importing…" : "Import version"}</Button>
        {touched && problem && <p role="alert" className="text-sm text-danger md:col-span-3">{problem}</p>}
        {phase.state === "error" && <div className="md:col-span-3"><ErrorNotice error={phase.error} /></div>}
        {phase.state === "done" && (
          <p role="status" className="text-sm text-ink md:col-span-3">
            {phase.data.message}{phase.data.change && <> {countsLine(phase.data.change.counts)}.</>}
          </p>
        )}
      </form>
    </Card>
  );
}

/* ---------- timeline ---------- */

function TimelineCard({ t, numbers, selected, onSelect, scope, onScope, days, onDays }: {
  t: Timeline; numbers: Map<string, number>; selected: string | null; onSelect: (versionId: string) => void;
  scope: "machine" | "line"; onScope: (s: "machine" | "line") => void; days: number; onDays: (d: number) => void;
}) {
  const bars = dailyCounts(t.events, t.start, t.end);
  const peak = Math.max(1, ...bars);
  const flagged = t.versions.filter((v) => t.flagged.includes(v.id));
  return (
    <Card>
      <CardHeader title="Changes against stops"
        subtitle={scope === "line" ? `Every machine on the line · last ${days} days` : `Last ${days} days`} />
      <div className="space-y-3 px-4 pb-4">
          <div className="flex flex-wrap gap-2 pt-3">
            <div role="group" aria-label="Scope" className="inline-flex rounded-md border border-line-strong">
              {(["machine", "line"] as const).map((s) => (
                <button key={s} type="button" aria-pressed={scope === s} onClick={() => onScope(s)}
                  className={cx("h-10 px-3 text-sm md:h-9", scope === s ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:text-ink")}>
                  {s === "machine" ? "This machine" : "Whole line"}</button>
              ))}
            </div>
            <div className="w-32">
              <Select aria-label="Period" value={days} onChange={(e) => onDays(Number(e.target.value))}>
                {[30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
              </Select>
            </div>
          </div>
        {flagged.map((v) => (
          <div key={v.id} role="note" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-ink">
            <span className="font-semibold">{RATE_LABEL.rose} after v{numbers.get(v.id)}</span>
            {scope === "line" && <> on {v.machine_name}</>}: {v.fault_rate && rateText(v.fault_rate)}.
            {v.fault_rate?.new_codes.length ? <> New codes after it: <span className="font-mono">{v.fault_rate.new_codes.join(", ")}</span>.</> : null}
            {v.note && <span className="block text-xs text-ink-muted">Note: {v.note}</span>}
          </div>
        ))}

        <div className="overflow-x-auto">
          <div className="relative min-w-[560px]" aria-label="Timeline of versions, stops and incidents">
            <div className="relative h-16 border-b border-line">
              {t.versions.map((v) => {
                const x = pct(v.imported_at, t.start, t.end);
                const rose = v.fault_rate?.status === "rose";
                return (
                  <button key={v.id} type="button" onClick={() => onSelect(v.id)} style={{ left: `${x}%` }}
                    title={`v${numbers.get(v.id)} · ${v.filename ?? ""} · ${when(v.imported_at)}`}
                    className={cx("absolute top-0 flex h-16 -translate-x-1/2 flex-col items-center focus-visible:outline-2 focus-visible:outline-accent",
                      selected === v.id ? "z-10" : "")}>
                    <span className={cx("rounded px-1.5 py-0.5 text-xs font-semibold tabular-nums",
                      rose ? "bg-danger text-white" : selected === v.id ? "bg-accent text-ink" : "bg-surface-sunken text-ink")}>
                      v{numbers.get(v.id)}</span>
                    <span className={cx("w-0.5 flex-1", rose ? "bg-danger" : "bg-line-strong")} />
                  </button>
                );
              })}
            </div>
            <div className="relative h-8 border-b border-line" aria-hidden>
              {t.events.map((e) => (
                <span key={e.id} style={{ left: `${pct(e.started_at, t.start, t.end)}%` }} title={`${e.reason_code ?? "Stop"} · ${when(e.started_at)}`}
                  className="absolute top-1.5 h-5 w-1 -translate-x-1/2 rounded-sm bg-danger/80" />
              ))}
              {t.incidents.map((i) => (
                <span key={i.id} style={{ left: `${pct(i.started_at, t.start, t.end)}%` }} title={i.title}
                  className="absolute top-2 size-3.5 -translate-x-1/2 rotate-45 border-2 border-info bg-surface" />
              ))}
            </div>
            <div className="flex h-10 items-end gap-px pt-1" aria-hidden>
              {bars.map((n, i) => (
                <span key={i} className={cx("flex-1 rounded-t-sm", n ? "bg-ink-faint" : "bg-surface-sunken")}
                  style={{ height: `${Math.max(8, (n / peak) * 100)}%` }} />
              ))}
            </div>
            <div className="mt-1 flex justify-between text-[11px] text-ink-faint"><span>{day(t.start)}</span><span>Stops per day</span><span>{day(t.end)}</span></div>
          </div>
        </div>
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
          <span><span className="mr-1 inline-block h-3 w-1 rounded-sm bg-danger/80 align-middle" />Unplanned stop ({t.events.length})</span>
          <span><span className="mr-1 inline-block size-2.5 rotate-45 border-2 border-info align-middle" />Incident ({t.incidents.length})</span>
          <span><span className="mr-1 inline-block rounded bg-danger px-1 text-[10px] font-semibold text-white">v</span>Fault rate rose after it</span>
        </p>
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer select-none">Rule {t.rule.key} · counts, not AI</summary>
          <p className="mt-1">{t.rule.text}</p>
          <p className="mt-1 text-ink-faint">{t.rule.source}</p>
        </details>
      </div>
    </Card>
  );
}

/* ---------- versions ---------- */

function NoteEditor({ v, onSaved }: { v: PlcVersion; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(v.note ?? "");
  const [phase, setPhase] = useState<Phase<PlcVersion>>({ state: "idle" });
  if (!open) return <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>{v.note ? "Edit note" : "Add note"}</Button>;
  return (
    <form className="flex w-full flex-col gap-2 sm:flex-row sm:items-end" onSubmit={async (e) => {
      e.preventDefault();
      setPhase({ state: "loading" });
      try { setPhase({ state: "done", data: await setNote(v.id, text) }); setOpen(false); onSaved(); }
      catch (error) { setPhase({ state: "error", error }); }
    }}>
      <Field label={`Note for ${v.filename ?? "this version"}`}>
        <Input value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} autoFocus />
      </Field>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={phase.state === "loading"}>Save note</Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
      {phase.state === "error" && <ErrorNotice error={phase.error} />}
    </form>
  );
}

function VersionsCard({ versions, timeline, numbers, selected, onCompare, onSaved }: {
  versions: PlcVersion[]; timeline: Timeline | null; numbers: Map<string, number>; selected: string | null;
  onCompare: (v: PlcVersion) => void; onSaved: () => void;
}) {
  const rates = new Map((timeline?.versions ?? []).map((v) => [v.id, v.fault_rate]));
  return (
    <Card>
      <CardHeader title="Versions" subtitle="Newest first. Times are when each export was imported." />
      <ul className="divide-y divide-line">
        {versions.map((v, i) => {
          const fr = rates.get(v.id);
          const hasPrev = i < versions.length - 1;
          return (
            <li key={v.id} className={cx("space-y-2 px-4 py-3", selected === v.id && "bg-accent-soft/40")}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-sm font-semibold">
                    <span className="tabular-nums">v{numbers.get(v.id)}</span>
                    <span className="ml-2 break-all font-mono text-[13px] font-normal">{v.filename ?? "Program export"}</span>
                  </p>
                  <p className="text-xs text-ink-muted">
                    {when(v.imported_at)} · {SOURCE_LABEL[v.source]} · {v.controller_name ?? "controller"} ·{" "}
                    <span className="font-mono" title={v.sha256}>#{shortHash(v.sha256)}</span>
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {fr && <Badge tone={RATE_TONE[fr.status]}>{RATE_LABEL[fr.status]}</Badge>}
                  {hasPrev && <Button size="sm" variant={selected === v.id ? "primary" : "secondary"} onClick={() => onCompare(v)}>
                    {selected === v.id ? "Shown below" : "Compare with previous"}</Button>}
                </div>
              </div>
              {fr && <p className="text-xs text-ink-muted">{rateText(fr)}</p>}
              {v.note && <p className="text-sm text-ink">{v.note}</p>}
              <NoteEditor v={v} onSaved={onSaved} />
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/* ---------- diff ---------- */

function Code({ text, tone }: { text: string | null; tone: "before" | "after" }) {
  if (text == null) return <p className="text-xs italic text-ink-faint">{tone === "before" ? "Not in the earlier version" : "Not in the later version"}</p>;
  return (
    <pre className={cx("overflow-x-auto whitespace-pre-wrap break-all rounded-md border px-2 py-1.5 font-mono text-xs leading-relaxed",
      tone === "before" ? "border-danger/30 bg-danger-soft/60" : "border-success/30 bg-success-soft/60")}>{text}</pre>
  );
}

function RungRow({ r }: { r: RungChange }) {
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={CHANGE_TONE[r.change]}>{CHANGE_LABEL[r.change]}</Badge>
        <span className="font-mono text-xs font-semibold">{r.citation}</span>
        {r.alarm_related && <Badge tone="info">Alarm bit</Badge>}
        {r.noise && <Badge>Noise</Badge>}
      </div>
      {(r.after_comment || r.before_comment) && (
        <p className="text-xs text-ink-muted">{r.after_comment ?? r.before_comment}
          {r.change === "comment" && r.before_comment !== r.after_comment && <> (was: {r.before_comment ?? "no comment"})</>}</p>
      )}
      {r.change !== "comment" && r.change !== "moved" && (
        <div className="grid gap-2 md:grid-cols-2">
          <div><p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-muted">Before</p><Code text={r.before_text} tone="before" /></div>
          <div><p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-muted">After</p><Code text={r.after_text} tone="after" /></div>
        </div>
      )}
    </li>
  );
}

function DiffCard({ d, numbers, includeNoise, onNoise }: {
  d: PlcDiff; numbers: Map<string, number>; includeNoise: boolean; onNoise: (v: boolean) => void;
}) {
  const c = d.counts;
  const noise = noiseLine(d.noise);
  const tags = sortTags(d.tags);
  return (
    <Card>
      <CardHeader title={`What changed · ${diffTitle(d, numbers)}`}
        subtitle={`${d.from_version.filename ?? "earlier"} → ${d.to_version.filename ?? "later"}`}
        actions={
          <label className="inline-flex min-h-10 items-center gap-2 text-sm text-ink-muted">
            <input type="checkbox" className="size-4 accent-accent" checked={includeNoise} onChange={(e) => onNoise(e.target.checked)} />
            Show noise
          </label>
        } />
      <div className="space-y-4 px-4 pb-4">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label="Rungs changed" value={c.rungs_changed ?? 0} hint={`${c.rungs_added ?? 0} added · ${c.rungs_removed ?? 0} removed`} tone="accent" />
          <Stat label="Presets and setpoints" value={(c.presets_changed ?? 0) + (c.setpoints_changed ?? 0)} />
          <Stat label="I/O configuration" value={c.io_changed ?? 0} />
          <Stat label="Alarm bits" value={c.alarm_bits_changed ?? 0} tone={c.alarm_bits_changed ? "danger" : undefined} />
        </div>
        {noise && <p className="text-xs text-ink-muted">{noise} {!includeNoise && "Tick “Show noise” to see them."}</p>}
        {d.truncated && <p className="text-xs text-danger">Large change: only the first part of the list is shown.</p>}
        {d.warnings.map((w) => <p key={w} className="text-xs text-ink-muted">{w}</p>)}

        {d.structure.length > 0 && (
          <section>
            <h3 className="mb-1 text-sm font-semibold">Programs and routines</h3>
            <ul className="flex flex-wrap gap-2">
              {d.structure.map((s) => (
                <li key={`${s.kind}:${s.name}`} className="flex items-center gap-1.5 rounded border border-line px-2 py-1 text-xs">
                  <Badge tone={s.change === "added" ? "success" : "danger"}>{s.change === "added" ? "Added" : "Removed"}</Badge>
                  <span>{s.kind}</span><span className="font-mono">{s.name}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section>
          <h3 className="text-sm font-semibold">Rungs and lines</h3>
          {d.rungs.length === 0 ? <p className="mt-1 text-sm text-ink-muted">No rung or structured-text changes.</p> : groupRungs(d.rungs).map((g) => (
            <div key={g.key}>
              <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">{g.key}</p>
              <ul className="divide-y divide-line">{g.rungs.map((r) => <RungRow key={`${r.change}:${r.citation}`} r={r} />)}</ul>
            </div>
          ))}
        </section>

        {tags.length > 0 && (
          <section>
            <h3 className="mb-1 text-sm font-semibold">Tags, presets and setpoints</h3>
            <ul className="divide-y divide-line rounded-md border border-line">
              {tags.map((t) => (
                <li key={`${t.scope}:${t.name}:${t.field}`} className="grid gap-1 px-3 py-2 text-sm md:grid-cols-[220px_160px_1fr] md:items-center">
                  <span className="min-w-0 break-all font-mono text-xs font-semibold">{t.name}<span className="font-normal text-ink-muted"> {fieldLabel(t)}</span></span>
                  <span><Badge tone={t.category === "preset" || t.category === "setpoint" ? "accent" : t.category === "io" ? "info" : "neutral"}>{CATEGORY_LABEL[t.category]}</Badge></span>
                  <span className="break-all font-mono text-xs">
                    {t.change === "changed" ? <><span className="text-ink-muted line-through">{t.before ?? "—"}</span> → <span className="font-semibold">{t.after ?? "—"}</span></>
                      : t.change === "added" ? <span>{t.after ?? t.data_type}</span> : <span className="text-ink-muted line-through">{t.before ?? t.data_type}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {d.modules.length > 0 && (
          <section>
            <h3 className="mb-1 text-sm font-semibold">I/O modules</h3>
            <ul className="space-y-1 text-sm">
              {d.modules.map((m) => (
                <li key={m.name} className="flex flex-wrap items-center gap-2">
                  <Badge tone={m.change === "added" ? "success" : m.change === "removed" ? "danger" : "accent"}>{CHANGE_LABEL[m.change]}</Badge>
                  <span className="font-mono text-xs font-semibold">{m.name}</span>
                  {m.change === "changed"
                    ? <span className="font-mono text-xs text-ink-muted">{Object.entries(m.fields).map(([k, [a, b]]) => `${k} ${String(a)} → ${String(b)}`).join(", ")}</span>
                    : <span className="font-mono text-xs text-ink-muted">{String((m.after ?? m.before)?.catalog_number ?? "")}{(m.after ?? m.before)?.slot != null && ` · slot ${String((m.after ?? m.before)?.slot)}`}</span>}
                </li>
              ))}
            </ul>
          </section>
        )}

        {d.alarms.length > 0 && (
          <section>
            <h3 className="mb-1 text-sm font-semibold">Alarm bits</h3>
            <ul className="space-y-1 text-sm">
              {d.alarms.map((a) => (
                <li key={`${a.operand}:${a.change}`} className="flex flex-wrap items-center gap-2">
                  <Badge tone={a.change === "added" ? "success" : "danger"}>{a.change === "added" ? "Now written" : "No longer written"}</Badge>
                  <span className="font-mono text-xs font-semibold">{a.operand}</span>
                  <span className="text-xs text-ink-muted">{a.citations.join(", ")}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        <p className="text-xs text-ink-faint">{d.read_only_note}</p>
      </div>
    </Card>
  );
}

/* ---------- evidence + summary ---------- */

function EvidenceCard({ machineId, d, timeline, onAttached }: {
  machineId: string; d: PlcDiff; timeline: Timeline | null; onAttached: () => void;
}) {
  const incidents = timeline?.incidents ?? [];
  const [target, setTarget] = useState<"incident" | "report">("incident");
  const [incidentId, setIncidentId] = useState(incidents[0]?.id ?? "");
  const [reportId, setReportId] = useState("");
  const [note, setNoteText] = useState("");
  const [phase, setPhase] = useState<Phase<AttachResult>>({ state: "idle" });
  const id = target === "incident" ? incidentId.trim() : reportId.trim();

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!id) return;
    setPhase({ state: "loading" });
    try {
      const r = await attachChange(machineId, d.change_id, target === "incident" ? { incident_id: id } : { problem_report_id: id }, note);
      setPhase({ state: "done", data: r });
      onAttached();
    } catch (error) { setPhase({ state: "error", error }); }
  }

  return (
    <Card>
      <CardHeader title="Attach as evidence" subtitle="Link this diff to an incident timeline or a 3D / 8D report." />
      <form onSubmit={submit} className="space-y-3 px-4 pb-4">
        <div role="radiogroup" aria-label="Attach to" className="flex gap-4 text-sm">
          {(["incident", "report"] as const).map((k) => (
            <label key={k} className="inline-flex min-h-10 items-center gap-2">
              <input type="radio" name="target" className="size-4 accent-accent" checked={target === k} onChange={() => setTarget(k)} />
              {k === "incident" ? "Incident" : "3D / 8D report"}
            </label>
          ))}
        </div>
        {target === "incident" ? (
          incidents.length ? (
            <Field label="Incident">
              <Select value={incidentId} onChange={(e) => setIncidentId(e.target.value)}>
                {incidents.map((i) => <option key={i.id} value={i.id}>{i.title} · {day(i.started_at)}</option>)}
              </Select>
            </Field>
          ) : (
            <Field label="Incident id" hint="No incident on this machine in the period shown: paste one from the incident page.">
              <Input value={incidentId} onChange={(e) => setIncidentId(e.target.value)} className="font-mono" />
            </Field>
          )
        ) : (
          <Field label="Report id" hint="From the 3D / 8D report page">
            <Input value={reportId} onChange={(e) => setReportId(e.target.value)} className="font-mono" />
          </Field>
        )}
        <Field label="Note (optional)">
          <Input value={note} maxLength={1000} onChange={(e) => setNoteText(e.target.value)} placeholder="Jams started after this download" />
        </Field>
        <Button type="submit" disabled={!id || phase.state === "loading"}>{phase.state === "loading" ? "Attaching…" : "Attach diff"}</Button>
        {phase.state === "error" && <ErrorNotice error={phase.error} />}
        {phase.state === "done" && (
          <p role="status" className="text-sm text-ink">
            {phase.data.created ? "Attached." : "Already attached."}
            {phase.data.incident_event_added && " Added to the incident timeline."}
            {phase.data.link.incident_id && <> <Link className="text-accent-strong underline" href={incidentHref(phase.data.link.incident_id)}>Open the incident</Link></>}
          </p>
        )}
        {d.links.length > 0 && (
          <p className="text-xs text-ink-muted">Attached to {d.links.filter((l) => l.incident_id).length} incident(s) and {d.links.filter((l) => l.problem_report_id).length} report(s).</p>
        )}
      </form>
    </Card>
  );
}

function SummaryCard({ changeId }: { changeId: string }) {
  const [phase, setPhase] = useState<Phase<DiffSummary>>({ state: "idle" });
  async function run() {
    setPhase({ state: "loading" });
    try { setPhase({ state: "done", data: await summarise(changeId) }); }
    catch (error) { setPhase({ state: "error", error }); }
  }
  return (
    <Card>
      <CardHeader title="In plain words" subtitle="Rewords the diff, cited to rungs. It never decides anything."
        actions={phase.state !== "done" && <Button size="sm" onClick={run} disabled={phase.state === "loading"}>
          {phase.state === "loading" ? "Summarising…" : "Summarise changes"}</Button>} />
      <div className="space-y-3 px-4 pb-4">
        {phase.state === "idle" && <p className="text-sm text-ink-muted">A short summary of what the changes do, most important first.</p>}
        {phase.state === "loading" && <div className="space-y-2" aria-busy="true"><Skeleton className="h-4" /><Skeleton className="h-4 w-3/4" /></div>}
        {phase.state === "error" && <ErrorNotice error={phase.error} />}
        {phase.state === "done" && (
          <>
            <Badge tone={phase.data.label === AI_LABEL ? "accent" : "neutral"}>{phase.data.label}</Badge>
            <p className="text-sm text-ink">{phase.data.summary}</p>
            {phase.data.highlights.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-sm">{phase.data.highlights.map((h) => <li key={h} className="font-mono text-xs">{h}</li>)}</ul>
            )}
            {phase.data.citations.length > 0 && (
              <p className="text-xs text-ink-muted">Cites: {phase.data.citations.map((c) => <span key={c} className="mr-2 font-mono">{c}</span>)}</p>
            )}
            <p className="text-xs text-ink-faint">{phase.data.read_only_note}</p>
          </>
        )}
      </div>
    </Card>
  );
}

/* ---------- page ---------- */

export function ChangesView({ machineId, changeId, mock }: { machineId: string; changeId?: string | null; mock?: string | null }) {
  const scenario: MockScenario = scenarioFrom(mock);
  const ctx = useLoad(async () => {
    try {
      const machine = await getMachine(machineId);
      const line = await getLine(machine.line_id);
      return { machine, line, plant: await getPlant(line.plant_id).catch(() => null) };
    } catch {
      return { machine: { id: machineId, name: "Capper 1", line_id: "" }, line: null, plant: null };
    }
  }, [machineId]);
  const machineName = ctx.data?.machine.name ?? "";
  const lineId = ctx.data?.line?.id ?? null;
  const [scope, setScope] = useState<"machine" | "line">("machine");
  const [days, setDays] = useState(90);
  const [pair, setPair] = useState<{ to: string | null; changeId: string | null }>({ to: null, changeId: changeId ?? null });
  const [includeNoise, setIncludeNoise] = useState(false);
  const versions = useLoad(() => listVersions(machineId, scenario), [machineId, scenario]);
  const timeline = useLoad(() => (ctx.data ? getTimeline(machineId, machineName, scope, lineId, days, scenario)
    : new Promise<Timeline>(() => {})), [machineId, machineName, scope, lineId, days, scenario]);
  const canDiff = (versions.data?.length ?? 0) > 1 || !!pair.changeId;
  const diff = useLoad(() => (canDiff ? getDiff(machineId, { to: pair.to, changeId: pair.changeId, includeNoise }, scenario)
    : Promise.resolve(null)), [machineId, pair, includeNoise, canDiff, scenario]);
  const numbers = versionNumbers([...(versions.data ?? []), ...(timeline.data?.versions ?? [])]);
  const selected = diff.data?.to_version.id ?? null;

  function select(versionId: string) {
    setPair({ to: versionId, changeId: null });
  }

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        ...(ctx.data?.plant ? [{ label: ctx.data.plant.name, href: `/plants/${enc(ctx.data.plant.id)}` }] : []),
        ...(ctx.data?.line ? [{ label: ctx.data.line.name, href: `/lines/${enc(ctx.data.line.id)}` }] : []),
        { label: machineName || "Machine", href: `/machines/${enc(machineId)}` },
        { label: "PLC changes" },
      ]} />
      <PageHeader title="PLC changes" eyebrow={machineName}
        description="Every imported program version, what changed between them, and how stops moved after each change." />
      <MachineTabs machineId={machineId} />

      {versions.error ? <ErrorNotice error={versions.error} /> : !versions.data ? (
        <div className="space-y-4"><Skeleton className="h-40" /><SkeletonRows rows={4} /></div>
      ) : (
        <div className="space-y-4">
          {versions.data.length === 0 && (
            <EmptyState title="No PLC program versions yet"
              body="Import the controller's L5X export below. Each later export becomes a new version, compared with the one before; the collector's folder watcher can upload them on a schedule." />
          )}
          <ImportCard machineId={machineId} onDone={() => { versions.reload(); timeline.reload(); setPair({ to: null, changeId: null }); }} />
          {versions.data.length > 0 && (
            timeline.error ? <ErrorNotice error={timeline.error} /> : timeline.data
              ? <TimelineCard t={timeline.data} numbers={numbers} selected={selected} onSelect={select} scope={scope} onScope={setScope}
                  days={days} onDays={setDays} />
              : <Skeleton className="h-48" />
          )}
          {versions.data.length === 1 && !pair.changeId && (
            <EmptyState title="One version so far" body="Import the next export after a change to see what changed." />
          )}
          {versions.data.length > 0 && (
            <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
              <div className="min-w-0 space-y-4">
                {diff.error ? <ErrorNotice error={diff.error} /> : diff.data
                  ? <DiffCard d={diff.data} numbers={numbers} includeNoise={includeNoise} onNoise={setIncludeNoise} />
                  : canDiff && <Skeleton className="h-64" />}
              </div>
              <div className="space-y-4">
                <VersionsCard versions={versions.data} timeline={timeline.data} numbers={numbers} selected={selected}
                  onCompare={(v) => select(v.id)} onSaved={versions.reload} />
                {diff.data && <SummaryCard key={diff.data.change_id} changeId={diff.data.change_id} />}
                {diff.data && <EvidenceCard key={`e-${diff.data.change_id}`} machineId={machineId} d={diff.data} timeline={timeline.data} onAttached={diff.reload} />}
              </div>
            </div>
          )}
          <p className="text-xs text-ink-faint">Read-only: versions are exported program files. Nothing on this page connects to or changes the PLC.</p>
        </div>
      )}
    </div>
  );
}
