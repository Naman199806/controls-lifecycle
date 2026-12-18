"use client";
/** A line book page (brief 202): title, place (plant › line › machine), owner, last updated and its sections in order. */
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, PageHeader, Select } from "@/components/ui/primitives";
import { useUndo } from "@/features/undo";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { AcksPanel } from "./acks";
import { book, BOOK_USE_API, downloadHistory } from "./api";
import { ActorBar, enc, errText, useActor } from "./bits";
import { KeyFactsCard } from "./key-facts";
import { SECTION_TYPES, whenText } from "./logic";
import { SectionCard } from "./section-card";
import type { Page } from "./types";

type Source = { kind: "line"; id: string } | { kind: "machine"; id: string } | { kind: "page"; id: string } | { kind: "plant"; id: string };

export function BookPageView({ source }: { source: Source }) {
  const actor = useActor();
  const { data: page, error, reload } = useLoad<Page>(
    () => source.kind === "line" ? book.linePage(source.id) : source.kind === "machine" ? book.machinePage(source.id) : source.kind === "plant" ? book.plantPage(source.id) : book.page(source.id),
    [source.kind, source.id, actor.id]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!page) return <SkeletonRows rows={8} label="Loading the page" />;
  return <PageBody page={page} reload={reload} />;
}

function PageBody({ page, reload }: { page: Page; reload: () => void }) {
  const [adding, setAdding] = useState(false);
  const [type, setType] = useState("notes");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const undoable = useUndo();
  const crumbs = [
    { label: "Line book", href: `/book?plant=${enc(page.plant_id)}` },
    ...page.path.map((p, i) => ({ label: p.name, href: i === page.path.length - 1 ? undefined : p.kind === "line" ? `/lines/${enc(p.id)}` : p.kind === "machine" ? `/machines/${enc(p.id)}` : `/plants/${enc(p.id)}` })),
    ...(page.kind === "free" ? [{ label: page.title }] : []),
  ];
  const line = page.path.find((p) => p.kind === "line")?.name;
  const machine = page.path.find((p) => p.kind === "machine")?.name;

  async function add() {
    setError("");
    try { await book.addSection(page.id, type); setAdding(false); reload(); } catch (e) { setError(errText(e)); }
  }
  /** Archiving acts at once and keeps everything; Undo restores the page on the server. */
  async function archive(next: boolean) {
    setError("");
    try {
      await book.archivePage(page.id, next); reload();
      if (next) undoable(`Archived ${page.title}.`, async () => { await book.archivePage(page.id, false); reload(); });
    } catch (e) { setError(errText(e)); }
  }
  async function exportHistory(format: "csv" | "pdf") {
    setNote(""); setError("");
    try { setNote(`Saved ${await downloadHistory(page.plant_id, format, page.id)}`); } catch (e) { setError(errText(e)); }
  }

  return (
    <div className="mx-auto max-w-[1100px]" data-testid="book-page">
      <Breadcrumbs items={crumbs} />
      <PageHeader eyebrow={page.path.map((p) => p.name).join(" › ") || "Line book"} title={page.title}
        description={`Owner: ${page.owner_name ?? "not set"} · updated ${whenText(page.updated_at)}. Everyone in the plant can read this page${page.restricted ? ", except it is Restricted to its owner, listed people and admins" : ""}.`}
        actions={<>{!BOOK_USE_API && <Badge tone="info">Sample data</Badge>}{page.restricted && <Badge tone="accent">Restricted</Badge>}</>} />
      <div className="mb-4"><ActorBar /></div>
      {page.archived && <p role="status" className="mb-4 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink" data-testid="archived-banner">This page is archived. It is hidden from the lists and nothing on it was deleted.</p>}
      {page.unacknowledged > 0 && (
        <p role="status" className="mb-4 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm text-ink" data-testid="unacked-banner">
          {page.unacknowledged} {page.unacknowledged === 1 ? "person hasn't" : "people haven't"} acknowledged a change on this page.
        </p>)}
      <AcksPanel pageId={page.id} onDone={reload} />
      {page.kind !== "free" && page.kind !== "plant" && <div className="mb-4"><KeyFactsCard pageId={page.id} /></div>}
      <div className="space-y-4">
        {page.sections.length === 0 && <EmptyState title="No sections yet" body="Add the first one below: contacts, notes, settings, safety rules and more." />}
        {page.sections.map((s) => <SectionCard key={`${s.id}-${s.version}`} section={s} plantId={page.plant_id} onChanged={reload} line={line} machine={machine} />)}
      </div>
      <Card className="mt-4">
        <div className="flex flex-wrap items-center gap-3 p-4">
          {adding ? (
            <>
              <Field label="Section type" hint="Controlled types need the teams' approval to change.">
                <Select aria-label="Section type" value={type} onChange={(e) => setType(e.target.value)} className="w-72">
                  {SECTION_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}{t.controlled ? " (controlled)" : ""}</option>)}
                </Select>
              </Field>
              <Button variant="primary" onClick={() => void add()}>Add section</Button><Button variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
            </>
          ) : <Button onClick={() => setAdding(true)}>Add a section</Button>}
          <span className="ml-auto flex flex-wrap items-center gap-2">
            {page.kind === "free" && (page.archived
              ? <Button size="sm" variant="ghost" onClick={() => void archive(false)}>Restore page</Button>
              : <Button size="sm" variant="ghost" onClick={() => void archive(true)}>Archive page</Button>)}
            <Button size="sm" variant="ghost" onClick={() => void exportHistory("csv")}>Export history (CSV)</Button>
            <Button size="sm" variant="ghost" onClick={() => void exportHistory("pdf")}>Export history (PDF)</Button>
            <Link href={`/book?plant=${enc(page.plant_id)}&tab=approvals`} className="text-sm font-medium text-accent-strong hover:underline">Approvals</Link>
          </span>
        </div>
        {note && <p role="status" className="px-4 pb-3 text-sm text-ink-muted">{note}</p>}
        {error && <p role="alert" className="px-4 pb-3 text-sm text-danger">{error}</p>}
      </Card>
    </div>
  );
}
