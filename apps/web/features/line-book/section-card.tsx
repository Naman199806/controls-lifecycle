"use client";
/** One section of a page (brief 202): its content, whether it is General or Controlled, and how to change it. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Field, Input } from "@/components/ui/primitives";
import { optimistic } from "@/lib/api/optimistic";
import { book } from "./api";
import { ContentEditor, ContentView, DiffTable, TextDiff } from "./content";
import { enc, errText } from "./bits";
import { whenText } from "./logic";
import { ProposeChange } from "./propose-change";
import type { Diff, Section, Version } from "./types";

export function SectionCard({ section: saved, plantId, onChanged, line, machine }: { section: Section; plantId: string; onChanged: () => void; line?: string; machine?: string }) {
  // Brief 260: a General edit shows at once; `local` is what the person just saved, dropped when the server refuses.
  const [local, setLocal] = useState<{ content: Section["content"]; title: string; for_version: number } | null>(null);
  const section: Section = local && local.for_version === saved.version ? { ...saved, content: local.content, title: local.title } : saved;
  const [mode, setMode] = useState<"view" | "edit" | "propose" | "history">("view");
  const [draft, setDraft] = useState(section.content);
  const [title, setTitle] = useState(section.title);
  const [error, setError] = useState("");

  async function save() {
    setError("");
    const r = await optimistic({
      apply: () => { setLocal({ content: draft, title, for_version: saved.version }); setMode("view"); },
      rollback: () => { setLocal(null); setMode("edit"); },   // back in the editor with the words still in it
      commit: () => book.saveSection(saved.id, { content: draft, title, base_version: saved.version }),
    });
    if (r.ok) onChanged(); else setError(errText(r.cause));
  }

  return (
    <Card role="region" aria-label={section.title} data-testid="section" data-section-type={section.type} data-controlled={section.controlled ? "true" : "false"} id={`section-${section.id}`}>
      <div className="flex flex-wrap items-start gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-ink [overflow-wrap:anywhere]">{section.title}</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            {section.version > 0 ? <>Version {section.version} · {section.updated_by_name} · {whenText(section.updated_at)}</> : "Nothing approved yet"}
          </p>
        </div>
        {section.controlled
          ? <Badge tone="accent">Controlled · approved by {section.team_names.join(", ") || "its teams"}</Badge>
          : <Badge>General · saved at once</Badge>}
        {section.ack && section.controlled && <Badge tone="info">People acknowledge changes</Badge>}
      </div>
      <div className="space-y-3 p-4">
        {mode === "edit" ? (
          <form className="space-y-3" aria-label={`Edit ${section.title}`} onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <Field label="Section title"><Input aria-label="Section title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
            <ContentEditor kind={section.content_kind} value={draft} onChange={setDraft} label={`Edit ${section.title}`} />
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            <div className="flex gap-2"><Button type="submit" variant="primary">Save</Button><Button type="button" variant="ghost" onClick={() => { setMode("view"); setError(""); }}>Cancel</Button></div>
            <p className="text-xs text-ink-muted">General sections are published as soon as you save. Every edit stays in the history with who and when, and anyone can put an older version back.</p>
          </form>
        ) : mode === "propose" ? (
          <ProposeChange section={section} line={line} machine={machine} onClose={() => setMode("view")} />
        ) : (
          <ContentView kind={section.content_kind} content={section.content} />
        )}
        {mode === "history" && <History section={section} onChanged={() => { setMode("view"); onChanged(); }} onClose={() => setMode("view")} />}
        {mode === "view" || mode === "history" ? (
          <div className="flex flex-wrap items-center gap-2">
            {section.controlled
              ? <Button size="sm" variant="primary" onClick={() => setMode("propose")}>Propose a change</Button>
              : <Button size="sm" variant="primary" onClick={() => { setDraft(section.content); setTitle(section.title); setMode("edit"); }}>Edit</Button>}
            <Button size="sm" variant="ghost" aria-expanded={mode === "history"} onClick={() => setMode(mode === "history" ? "view" : "history")}>History</Button>
            {section.open_changes > 0 && <Link href={`/book?plant=${enc(plantId)}&tab=approvals`} className="text-xs font-medium text-accent-strong hover:underline">{section.open_changes} open change request{section.open_changes === 1 ? "" : "s"}</Link>}
          </div>
        ) : null}
      </div>
    </Card>
  );
}

function History({ section, onChanged, onClose }: { section: Section; onChanged: () => void; onClose: () => void }) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [shown, setShown] = useState<{ version: number; section: Section; diff: Diff } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { let live = true; book.versions(section.id).then((v) => { if (live) setVersions(v); }, (e) => { if (live) setError(errText(e)); }); return () => { live = false; }; }, [section.id, section.version]);

  async function open(n: number) {
    try { const [s, d] = await Promise.all([book.version(section.id, n), book.diff(section.id, n)]); setShown({ version: n, section: s, diff: d }); } catch (e) { setError(errText(e)); }
  }
  async function revert(n: number) {
    try { await book.revert(section.id, n); onChanged(); } catch (e) { setError(errText(e)); }
  }
  return (
    <div className="rounded-md border border-line bg-surface-sunken p-3" data-testid="history">
      <div className="mb-2 flex items-center gap-2"><h3 className="text-sm font-medium text-ink">History</h3><Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>Close</Button></div>
      {versions === null ? <p className="text-sm text-ink-muted">Loading history…</p> : versions.length === 0 ? <p className="text-sm text-ink-muted">No versions yet.</p> : (
        <ol className="space-y-1" aria-label="Versions">{versions.map((v) => (
          <li key={v.version} className="flex flex-wrap items-center gap-2 text-sm">
            <button type="button" className="font-medium text-accent-strong hover:underline" onClick={() => void open(v.version)}>Version {v.version}</button>
            <span className="text-ink-muted">{v.by_name} · {whenText(v.created_at)} · {v.summary}{v.reverted_to ? ` (version ${v.reverted_to})` : ""}</span>
            {!section.controlled && v.version !== section.version && <Button size="sm" variant="ghost" onClick={() => void revert(v.version)}>Revert to this</Button>}
          </li>))}</ol>
      )}
      {shown && (
        <div className="mt-3 space-y-2 border-t border-line pt-3">
          <p className="text-sm font-medium text-ink">Version {shown.version} against {shown.diff.from_version ? `version ${shown.diff.from_version}` : "nothing"}: <span className="font-normal text-ink-muted">{shown.diff.summary}</span></p>
          {shown.diff.kind === "rich_text" ? <TextDiff lines={shown.diff.lines} /> : <DiffTable columns={shown.diff.columns} rows={shown.diff.rows} />}
          <details><summary className="cursor-pointer text-xs text-ink-muted">Show version {shown.version} as it was</summary><div className="mt-2"><ContentView kind={shown.section.content_kind} content={shown.section.content} /></div></details>
        </div>
      )}
      {section.controlled && <p className="mt-2 text-xs text-ink-muted">A Controlled section is put back by proposing that version as a change.</p>}
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    </div>
  );
}
