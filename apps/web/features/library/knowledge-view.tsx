"use client";
/** Machine › Knowledge (brief 106): an editable page per machine in markdown sections (overview, known issues and
 *  fixes, settings, tips, contacts), versioned with who and when; restore an old version. AI suggests cited
 *  additions from resolved incidents, approved 8D root causes and work orders; a person accepts, edits or rejects
 *  each, and the page is never edited without that. Linked manuals, SOPs and library documents; export. */
import { MachineSops } from "@/features/sops/embeds/machine-sops";
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { MachineTabs } from "@/features/machines/machine-tabs";
import { MarkdownView } from "@/features/migration/markdown-view";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { decideSuggestion, download, getKnowledge, restoreSection, saveSection, sectionHistory, suggestKnowledge } from "./api";
import { fmtDate, sectionTitle } from "./logic";
import type { Knowledge, KnowledgeSuggestion, SectionNote, SuggestOut } from "./types";

const NO_CITES = new Map();
const enc = encodeURIComponent;

export function KnowledgeView({ machineId }: { machineId: string }) {
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const k = useLoad(() => getKnowledge(machineId), [machineId]);
  const [err, setErr] = useState<unknown>(null);
  const [run, setRun] = useState<SuggestOut | null>(null);
  const [asking, setAsking] = useState(false);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  const { machine, line, plant } = ctx.data;
  async function ask() {
    setAsking(true); setErr(null);
    try { setRun(await suggestKnowledge(machineId)); k.reload(); } catch (x) { setErr(x); } finally { setAsking(false); }
  }
  async function dl(path: string) { setErr(null); try { await download(path); } catch (x) { setErr(x); } }
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` }, { label: machine.name, href: `/machines/${enc(machine.id)}` },
        { label: "Knowledge" },
      ]} />
      <PageHeader eyebrow={machine.name} title="Knowledge"
        description="What the people who run and fix this machine know, in one place that keeps improving. Edit any section; every save is a version you can restore. AI proposes cited additions from fixed breakdowns; a person decides."
        actions={<>
          {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
          {k.data && <><Button size="sm" onClick={() => dl(k.data!.md_path)}>Export Markdown</Button><Button size="sm" onClick={() => dl(k.data!.pdf_path)}>Export PDF</Button></>}
        </>} />
      <MachineTabs machineId={machine.id} lineId={line.id} />
      {err != null && <div className="mb-4"><ErrorNotice error={err} /></div>}
      {k.error != null ? <ErrorNotice error={k.error} />
        : !k.data ? <SkeletonRows rows={8} label="Loading knowledge" />
        : (
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
            <div className="grid content-start gap-4">
              {k.data.sections.map((s) => <SectionCard key={s.section} machineId={machineId} note={s} onSaved={k.reload} />)}
            </div>
            <div className="grid content-start gap-4">
              <Suggestions k={k.data} run={run} asking={asking} onAsk={ask} onDecided={k.reload} />
              <Linked k={k.data} />
              <MachineSops machineId={machine.id} lineId={line.id} />
            </div>
          </div>
        )}
    </div>
  );
}

function SectionCard({ machineId, note, onSaved }: { machineId: string; note: SectionNote; onSaved: () => void }) {
  const [edit, setEdit] = useState<string | null>(null);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [hist, setHist] = useState<SectionNote[] | null>(null);
  async function save() {
    setBusy(true); setErr(null);
    try { await saveSection(machineId, note.section, edit ?? "", note.version, why.trim() || undefined); setEdit(null); setWhy(""); onSaved(); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  }
  async function history() {
    setErr(null);
    try { setHist(hist ? null : await sectionHistory(machineId, note.section)); } catch (x) { setErr(x); }
  }
  async function restore(v: number) {
    setBusy(true); setErr(null);
    try { await restoreSection(machineId, note.section, v); setHist(null); onSaved(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <Card>
      <CardHeader title={sectionTitle(note.section)}
        subtitle={note.version ? `Version ${note.version} · ${fmtDate(note.edited_at)}${note.note ? ` · ${note.note}` : ""}` : "Not written yet"}
        actions={edit === null ? <>
          {note.version > 0 && <Button size="sm" variant="ghost" onClick={history}>{hist ? "Hide history" : "History"}</Button>}
          <Button size="sm" onClick={() => setEdit(note.body)}>Edit</Button>
        </> : undefined} />
      <div className="px-4 py-3">
        {edit !== null ? (
          <div className="grid gap-2">
            <textarea aria-label={`${sectionTitle(note.section)} (markdown)`} value={edit} onChange={(e) => setEdit(e.target.value)} rows={Math.max(5, edit.split("\n").length + 1)}
              className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-[13px] focus:border-accent focus:outline-none" />
            <input aria-label="What changed" value={why} onChange={(e) => setWhy(e.target.value)} placeholder="What changed (optional)" maxLength={500}
              className="h-10 rounded-md border border-line-strong bg-surface px-3 text-sm focus:border-accent focus:outline-none md:h-9" />
            <div className="flex gap-2">
              <Button variant="primary" disabled={busy} onClick={save}>Save version {note.version + 1}</Button>
              <Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
            </div>
          </div>
        ) : note.body.trim() ? <MarkdownView md={note.body} citations={NO_CITES} />
          : <p className="text-sm text-ink-muted">Nothing here yet. Edit to add it.</p>}
        {hist && (
          <ol className="mt-3 grid gap-1 border-t border-line pt-3 text-sm">
            {hist.map((h) => (
              <li key={h.version} className="flex flex-wrap items-center gap-2">
                <span className="font-mono">v{h.version}</span>
                <span className="text-ink-muted">{fmtDate(h.edited_at)}{h.note ? ` · ${h.note}` : ""}{h.suggestion_id ? " · from an AI suggestion" : ""}</span>
                {h.version !== note.version && <Button size="sm" variant="ghost" disabled={busy} onClick={() => restore(h.version)}>Restore</Button>}
              </li>
            ))}
          </ol>
        )}
        {err != null && <div className="mt-2"><ErrorNotice error={err} /></div>}
      </div>
    </Card>
  );
}

function Suggestions({ k, run, asking, onAsk, onDecided }: { k: Knowledge; run: SuggestOut | null; asking: boolean; onAsk: () => void; onDecided: () => void }) {
  return (
    <Card>
      <CardHeader title="Suggested updates" subtitle="AI suggestion · needs review. Each one cites the incident, 8D or work order it came from."
        actions={<Button size="sm" variant="primary" disabled={asking} onClick={onAsk}>{asking ? "Reading…" : "Suggest updates"}</Button>} />
      <div className="grid gap-3 px-4 py-3">
        {run && run.ai_status !== "ok" && run.message && <p className="text-sm text-ink-muted" role="status">{run.message}</p>}
        {run && run.ai_status === "ok" && <p className="text-sm text-ink-muted" role="status">{run.created.length} new from {run.sources_seen} sources{run.dropped.length ? `; ${run.dropped.length} dropped by the safety and citation checks` : ""}.</p>}
        {k.suggestions.length === 0 ? <p className="text-sm text-ink-muted">Nothing waiting. New resolved incidents, approved 8D reports and work orders on this machine are read when you ask.</p>
          : k.suggestions.map((s) => <SuggestionCard key={s.id} s={s} onDecided={onDecided} />)}
      </div>
    </Card>
  );
}

function SuggestionCard({ s, onDecided }: { s: KnowledgeSuggestion; onDecided: () => void }) {
  const [text, setText] = useState(s.text);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function decide(d: "accept" | "reject") {
    setBusy(true); setErr(null);
    try { await decideSuggestion(s.id, d, d === "accept" ? text.trim() : undefined); onDecided(); } catch (x) { setErr(x); setBusy(false); }
  }
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <div className="flex items-center gap-2 text-xs"><Badge tone="info">AI suggestion</Badge><span className="text-ink-muted">Add to {sectionTitle(s.section)}</span></div>
      {editing
        ? <textarea aria-label="Edit the suggestion" value={text} onChange={(e) => setText(e.target.value)} rows={3} className="mt-2 w-full rounded-md border border-line-strong bg-surface px-2 py-1 text-sm focus:border-accent focus:outline-none" />
        : <p className="mt-1.5 text-sm text-ink">{text}</p>}
      <ul className="mt-1.5 grid gap-0.5 text-xs text-ink-muted">
        {s.cites.map((c) => (
          <li key={`${c.kind}:${c.id}`}>Cites {c.kind.replace("_", " ")}: {c.href ? <Link className="text-info underline underline-offset-2" href={c.href}>{c.label}</Link> : c.label}</li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy || !text.trim()} onClick={() => decide("accept")}>{text !== s.text ? "Accept edited" : "Accept"}</Button>
        <Button size="sm" onClick={() => setEditing((v) => !v)}>{editing ? "Done editing" : "Edit"}</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide("reject")}>Reject</Button>
      </div>
      {err != null && <div className="mt-2"><ErrorNotice error={err} /></div>}
    </div>
  );
}

function Linked({ k }: { k: Knowledge }) {
  const L = [["Manuals", k.links.manuals], ["SOPs", k.links.sops], ["Process parameters", k.links.process], ["Incidents", k.links.incidents]];
  return (
    <Card>
      <CardHeader title="Linked to this machine" />
      <div className="grid gap-3 px-4 py-3 text-sm">
        <div className="flex flex-wrap gap-2">
          {L.map(([label, href]) => href && <Link key={label} href={href} className="rounded-full border border-line px-3 py-1 text-ink-muted hover:text-ink">{label}</Link>)}
        </div>
        {k.documents.length === 0 ? <p className="text-ink-muted">No library documents linked yet. Upload them in the line&apos;s Engineering library with this machine selected.</p> : (
          <ul className="grid gap-1">
            {k.documents.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2">
                <Link className="font-medium hover:underline" href={d.href}>{d.title}</Link>
                <span className="text-xs text-ink-muted">{d.kind_label}</span>
                {d.current_label ? <Badge tone="success">Rev {d.current_label}</Badge> : <Badge>Draft</Badge>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
