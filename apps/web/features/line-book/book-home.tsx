"use client";
/** The plant's line book (brief 202): search, pages, recently changed, announcements, what waits for you, approvals and settings. */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { getPlant, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { AcksList } from "./acks";
import { book, BOOK_USE_API, downloadHistory } from "./api";
import { ActorBar, enc, errText, StatusBadge, useActor } from "./bits";
import { SettingsPanel } from "./settings-panel";
import { SECTION_TYPES, whenText } from "./logic";
import type { ChangeSummary, Overview, PageSummary, SearchHit } from "./types";

type Tab = "pages" | "approvals" | "settings";
const TABS: { key: Tab; label: string }[] = [{ key: "pages", label: "Pages" }, { key: "approvals", label: "Approvals" }, { key: "settings", label: "Settings" }];
const KIND_LABEL: Record<string, string> = { plant: "Plant", line: "Line", machine: "Machine", free: "Page" };

export function BookHome() {
  const params = useSearchParams();
  const wanted = params.get("plant");
  const tab = (TABS.find((t) => t.key === params.get("tab"))?.key ?? "pages") as Tab;
  const actor = useActor();
  const ctx = useLoad(async () => {
    const plant = wanted ? await getPlant(wanted) : (await listPlants())[0];
    return { plant: plant ?? null, overview: plant ? await book.overview(plant.id) : null };
  }, [wanted, actor.id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading the line book" />;
  const { plant, overview } = ctx.data;
  if (!plant || !overview) return <EmptyState title="No plant yet" body="Add a plant and a line first, then the line book has somewhere to live." />;
  return (
    <div className="mx-auto max-w-[1100px]" data-testid="book-home">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${enc(plant.id)}` }, { label: "Line book" }]} />
      <PageHeader eyebrow={plant.name} title="Line book"
        description="One place for contacts, shift patterns, settings, recipes, safety rules and how-tos. Anyone adds general information; a change to how the line is run is approved by the teams it affects."
        actions={!BOOK_USE_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      <div className="mb-3"><ActorBar /></div>
      <nav aria-label="Line book sections" className="mb-4 flex gap-1 border-b border-line">
        {TABS.map((t) => (
          <Link key={t.key} href={`/book?plant=${enc(plant.id)}&tab=${t.key}`} aria-current={tab === t.key ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === t.key ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink"}`}>
            {t.label}{t.key === "approvals" && overview.waiting_for_you.length > 0 && <span className="ml-1.5 rounded-full bg-accent px-1.5 text-xs text-accent-ink" data-testid="waiting-count">{overview.waiting_for_you.length}</span>}
          </Link>))}
      </nav>
      {tab === "pages" && <PagesTab plantId={plant.id} o={overview} reload={ctx.reload} />}
      {tab === "approvals" && <ApprovalsTab plantId={plant.id} o={overview} />}
      {tab === "settings" && <SettingsPanel plantId={plant.id} />}
    </div>
  );
}

function PagesTab({ plantId, o, reload }: { plantId: string; o: Overview; reload: () => void }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  async function search(value: string) {
    setQ(value);
    if (value.trim().length < 2) { setHits(null); return; }
    try { setHits(await book.search(plantId, value)); } catch (e) { setError(errText(e)); }
  }
  async function create() {
    setError("");
    try { const p = await book.createPage(plantId, { title }); router.push(`/book/${enc(p.id)}`); } catch (e) { setError(errText(e)); }
  }
  async function history(format: "csv" | "pdf") {
    setError(""); setNote("");
    try { setNote(`Saved ${await downloadHistory(plantId, format)}`); } catch (e) { setError(errText(e)); }
  }

  const byKind = (k: PageSummary["kind"]) => o.pages.filter((p) => p.kind === k);
  return (
    <div className="space-y-4">
      <AcksList acks={o.my_acks} onDone={reload} />
      <Card>
        <div className="p-4">
          <Field label="Search the book" hint="Page titles and the words inside sections."><Input type="search" aria-label="Search the line book" value={q} onChange={(e) => void search(e.target.value)} placeholder="Fill volume, lockout, night shift…" /></Field>
          {hits && (
            <ul className="mt-3 divide-y divide-line rounded-md border border-line" aria-label="Search results" data-testid="search-results">
              {hits.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">Nothing found for “{q}”.</li>}
              {hits.map((h, i) => (
                <li key={`${h.page_id}${h.section_id}${i}`} className="px-3 py-2 text-sm">
                  <Link href={`/book/${enc(h.page_id)}${h.section_id ? `#section-${enc(h.section_id)}` : ""}`} className="font-medium text-accent-strong hover:underline">{h.section_title ?? h.page_title}</Link>
                  <span className="ml-2 text-xs text-ink-muted">{h.section_title ? h.page_title : "Page"}</span>
                  <p className="text-xs text-ink-muted [overflow-wrap:anywhere]">{h.snippet}</p>
                </li>))}
            </ul>)}
        </div>
      </Card>

      {o.announcements.length > 0 && (
        <Card data-testid="announcements"><CardHeader title="Announcements" />
          <ul className="divide-y divide-line">{o.announcements.map((a) => (
            <li key={a.section_id} className="px-4 py-3 text-sm"><p className="whitespace-pre-wrap text-ink [overflow-wrap:anywhere]">{a.text}</p>
              <p className="mt-1 text-xs text-ink-muted"><Link href={`/book/${enc(a.page_id)}`} className="hover:underline">{a.page_title}</Link> · {a.by_name} · {whenText(a.updated_at)}</p></li>))}</ul></Card>)}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card><CardHeader title="Pages" subtitle="Every page is readable by everyone in the plant." />
          <div className="space-y-3 p-4">
            {(["plant", "line", "machine", "free"] as const).map((k) => byKind(k).length > 0 && (
              <div key={k}><h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-muted">{k === "free" ? "Other pages" : `${KIND_LABEL[k]} pages`}</h3>
                <ul className="space-y-1">{byKind(k).map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm" data-testid="page-row">
                    <Link href={`/book/${enc(p.id)}`} className="font-medium text-accent-strong hover:underline">{p.title}</Link>
                    {p.restricted && <Badge tone="accent">Restricted</Badge>}
                    {p.unacknowledged > 0 && <Badge tone="info">{p.unacknowledged} to acknowledge</Badge>}
                    <span className="ml-auto text-xs text-ink-muted">{whenText(p.updated_at)}</span></li>))}</ul></div>))}
            {o.pages.length === 0 && <p className="text-sm text-ink-muted">No pages yet. Open a line or machine and its page is made from a template.</p>}
          </div>
          <form className="flex flex-wrap items-end gap-2 border-t border-line p-4" aria-label="New page" onSubmit={(e) => { e.preventDefault(); if (title.trim()) void create(); }}>
            <Field label="New free page"><Input aria-label="New page title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Night shift handbook" maxLength={200} /></Field>
            <Button type="submit" variant="primary" disabled={!title.trim()}>Create page</Button>
          </form>
        </Card>
        <Card><CardHeader title="Recently changed" />
          <ul className="divide-y divide-line">{o.recent.length === 0 && <li className="px-4 py-3 text-sm text-ink-muted">Nothing yet.</li>}
            {o.recent.map((r, i) => (
              <li key={`${r.section_id}${r.version}${i}`} className="px-4 py-2 text-sm"><Link href={`/book/${enc(r.page_id)}#section-${enc(r.section_id)}`} className="font-medium text-accent-strong hover:underline">{r.section_title}</Link>
                <span className="ml-2 text-xs text-ink-muted">{r.page_title} · v{r.version} · {r.by_name} · {whenText(r.created_at)}</span></li>))}</ul></Card>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="ghost" onClick={() => void history("csv")}>Export history (CSV)</Button>
        <Button size="sm" variant="ghost" onClick={() => void history("pdf")}>Export history (PDF)</Button>
        {note && <span role="status" className="text-sm text-ink-muted">{note}</span>}
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

function ChangeRow({ c }: { c: ChangeSummary }) {
  return (
    <li className="flex flex-wrap items-center gap-2 px-4 py-3 text-sm" data-testid="change-row" data-ref={c.ref}>
      <Link href={`/book/changes/${enc(c.id)}`} className="font-medium text-accent-strong hover:underline">{c.ref}</Link>
      <span className="min-w-0 flex-1 text-ink [overflow-wrap:anywhere]">{c.title}</span>
      <StatusBadge status={c.status} />
      {c.status === "in_review" && c.pending.length > 0 && <span className="text-xs text-ink-muted">Waiting for {c.pending.join(", ")}</span>}
      <span className="text-xs text-ink-muted">{c.requested_by_name} · {whenText(c.updated_at)}</span>
    </li>
  );
}

function ApprovalsTab({ plantId, o }: { plantId: string; o: Overview }) {
  const actor = useActor();
  const [filter, setFilter] = useState("open");
  const list = useLoad(() => book.changes(plantId, { status: filter === "all" ? undefined : filter }), [plantId, filter, actor.id]);
  return (
    <div className="space-y-4">
      <Card data-testid="waiting-for-you"><CardHeader title="Waiting for you" subtitle="Change requests where your team still has to answer." />
        {o.waiting_for_you.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">Nothing is waiting for you.</p> : <ul className="divide-y divide-line">{o.waiting_for_you.map((c) => <ChangeRow key={c.id} c={c} />)}</ul>}
      </Card>
      {o.reminders.length > 0 && (
        <Card data-testid="reminders"><CardHeader title="Reminders" subtitle="Requests that have been in review for a day or more. The notification channels of the teams page pick these up; nothing is sent from the demo." />
          <ul className="divide-y divide-line">{o.reminders.map((r) => (
            <li key={r.change_id} className="px-4 py-2 text-sm"><Link href={`/book/changes/${enc(r.change_id)}`} className="font-medium text-accent-strong hover:underline">{r.ref}</Link>
              <span className="ml-2">{r.level === "escalate" ? "Escalate" : "Remind"} {r.waiting_teams.join(", ")}</span>
              <span className="ml-2 text-xs text-ink-muted">{r.level === "escalate" && r.escalate_to.length ? `to ${r.escalate_to.join(", ")}` : r.remind.length ? `team leads: ${r.remind.join(", ")}` : ""}</span></li>))}</ul></Card>)}
      <Card><CardHeader title="Change requests" actions={
        <Select aria-label="Show" value={filter} onChange={(e) => setFilter(e.target.value)} className="h-8 w-44">
          <option value="open">Open</option><option value="published">Published</option><option value="rejected">Rejected</option><option value="all">All</option>
        </Select>} />
        {list.error != null ? <div className="p-4"><ErrorNotice error={list.error} /></div> : !list.data ? <SkeletonRows rows={3} /> : list.data.length === 0
          ? <p className="px-4 pb-4 text-sm text-ink-muted">No change requests here.</p> : <ul className="divide-y divide-line">{list.data.map((c) => <ChangeRow key={c.id} c={c} />)}</ul>}
      </Card>
      <p className="text-xs text-ink-muted">Section types: {SECTION_TYPES.filter((t) => t.controlled).map((t) => t.label).join(", ")} are Controlled by default. An admin can change that in Settings.</p>
    </div>
  );
}
