"use client";
/** One change request (brief 202): the old and new side by side, each required team's state, the comment thread (the same
 *  text component as tickets, brief 195) and the decision buttons for a person on a team that still has to answer. */
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { Avatar, RichText } from "@/features/tickets/bits";
import { book, BOOK_USE_API } from "./api";
import { ActorBar, enc, errText, StatusBadge, TeamBadge, useActor } from "./bits";
import { ContentView, DiffTable, TextDiff } from "./content";
import { whenText } from "./logic";
import type { ChangeDetail, TeamState } from "./types";

export function ChangeView({ id }: { id: string }) {
  const actor = useActor();
  const { data: c, error, reload } = useLoad(() => book.change(id), [id, actor.id]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!c) return <SkeletonRows rows={8} label="Loading the change request" />;
  return <Body c={c} reload={reload} />;
}

function Body({ c, reload }: { c: ChangeDetail; reload: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<null | { team: TeamState; decision: "reject" | "changes" }>(null);
  const [why, setWhy] = useState("");
  const [text, setText] = useState("");

  async function run(fn: () => Promise<unknown>) { setError(""); setBusy(true); try { await fn(); setAsking(null); setWhy(""); reload(); } catch (e) { setError(errText(e)); } finally { setBusy(false); } }
  const inReview = c.status === "in_review";
  const mineToDecide = inReview && !c.mine ? c.teams.filter((t) => t.mine && t.state === "pending") : [];
  const people = { people: [], machines: [] };

  return (
    <div className="mx-auto max-w-[1100px]" data-testid="change-page">
      <Breadcrumbs items={[{ label: "Line book", href: `/book?plant=${enc(c.plant_id)}&tab=approvals` }, ...(c.page_id ? [{ label: c.page_title ?? "Page", href: `/book/${enc(c.page_id)}` }] : []), { label: c.ref }]} />
      <PageHeader eyebrow={`${c.ref} · ${c.section_label}`} title={c.title}
        description={`Asked by ${c.requested_by_name} on ${whenText(c.created_at)}. ${c.kind === "make_general" ? "Turning a Controlled section type into General needs the same approval." : `The page keeps showing version ${c.current_version ?? c.base_version} until it is published.`}`}
        actions={<><StatusBadge status={c.status} />{!BOOK_USE_API && <Badge tone="info">Sample data</Badge>}</>} />
      <div className="mb-4"><ActorBar /></div>
      {c.stale && <p role="alert" className="mb-4 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm">Another change was published to this section after this one was started. Review it against version {c.current_version} before it goes on.</p>}

      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader title="What changes" subtitle={c.diff?.summary} />
            <div className="min-w-0 p-4">
              {c.kind === "make_general" ? <p className="text-sm text-ink">{c.reason}</p>
                : c.diff ? (c.diff.kind === "rich_text" ? <TextDiff lines={c.diff.lines} /> : <DiffTable columns={c.diff.columns} rows={c.diff.rows} />) : null}
            </div>
            {c.kind === "edit" && c.proposed_content && c.content_kind && (
              <details className="border-t border-line px-4 py-3"><summary className="cursor-pointer text-sm text-ink-muted">Show the proposed version as it will read</summary><div className="mt-2"><ContentView kind={c.content_kind} content={c.proposed_content} /></div></details>)}
          </Card>
          <Card>
            <CardHeader title="Why, and what it affects" />
            <dl className="grid gap-3 p-4 text-sm sm:grid-cols-2">
              <div className="sm:col-span-2"><dt className="text-xs text-ink-muted">Reason</dt><dd className="text-ink [overflow-wrap:anywhere]">{c.reason || "No reason given."}</dd></div>
              <div><dt className="text-xs text-ink-muted">Lines</dt><dd>{(c.impact.lines ?? []).join(", ") || "Not stated"}</dd></div>
              <div><dt className="text-xs text-ink-muted">Machines</dt><dd>{(c.impact.machines ?? []).join(", ") || "Not stated"}</dd></div>
              <div><dt className="text-xs text-ink-muted">Shifts</dt><dd>{(c.impact.shifts ?? []).join(", ") || "Not stated"}</dd></div>
              <div><dt className="text-xs text-ink-muted">Effective date</dt><dd data-testid="effective">{c.effective_on ?? "When approved"}</dd></div>
              {c.attachments.length > 0 && <div className="sm:col-span-2"><dt className="text-xs text-ink-muted">Photos</dt><dd>{c.attachments.map((a) => a.name).join(", ")}</dd></div>}
              {c.moc_ref && <div><dt className="text-xs text-ink-muted">Management of change</dt><dd><Link className="font-medium text-accent-strong hover:underline" href={c.page_id ? `/book/${enc(c.page_id)}` : "#"}>{c.moc_ref}</Link> · {c.moc_status}</dd></div>}
              {c.ticket_id && <div><dt className="text-xs text-ink-muted">Ticket</dt><dd><Link className="font-medium text-accent-strong hover:underline" href={`/tickets/${enc(c.ticket_id)}`}>Open the ticket</Link></dd></div>}
            </dl>
          </Card>
          <Card>
            <CardHeader title="Thread" subtitle="Comments and every step, in time order." />
            <ol className="divide-y divide-line" aria-label="Thread">
              {c.events.map((e) => e.kind === "comment" ? (
                <li key={e.id} className="space-y-1 px-4 py-3" data-testid="comment">
                  <div className="flex items-center gap-2 text-xs text-ink-muted"><Avatar person={{ id: e.by_id ?? e.by_name, name: e.by_name }} /><span className="font-medium text-ink">{e.by_name}</span><span>{whenText(e.created_at)}</span></div>
                  <RichText text={e.body} ctx={people} numberToId={() => null} />
                </li>) : (
                <li key={e.id} className="flex flex-wrap items-center gap-x-2 px-4 py-2 text-sm text-ink-muted" data-testid="event"><span aria-hidden className="h-1.5 w-1.5 rounded-full bg-line-strong" /><span className="text-ink">{e.body}</span><span className="text-xs">{e.by_name} · {whenText(e.created_at)}</span></li>))}
            </ol>
            <form aria-label="Add a comment" className="space-y-2 border-t border-line p-4" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void run(async () => { await book.comment(c.id, text); setText(""); }); }}>
              <Field label="Comment" hint="Plain text. **bold**, lines starting with - make a list.">
                <textarea aria-label="Comment" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={4000} placeholder="Ask a question or add a photo's context"
                  className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
              </Field>
              <Button type="submit" variant="primary" disabled={busy || !text.trim()}>Comment</Button>
            </form>
          </Card>
        </div>

        <aside className="space-y-4">
          <Card data-testid="teams">
            <CardHeader title="Teams that must approve" subtitle="All of them. Any one can reject or ask for changes." />
            <ul className="divide-y divide-line">
              {c.teams.map((t) => (
                <li key={t.team_id} className="space-y-1 px-4 py-3 text-sm" data-testid="team-state" data-team={t.name}>
                  <div className="flex items-center gap-2"><span className="font-medium text-ink">{t.name}</span><span className="ml-auto"><TeamBadge state={t.state} /></span></div>
                  {t.by_name && <p className="text-xs text-ink-muted">{t.by_name}{t.at ? ` · ${whenText(t.at)}` : ""}</p>}
                  {t.comment && <p className="text-xs text-ink [overflow-wrap:anywhere]">{t.comment}</p>}
                  {inReview && t.state === "pending" && !c.mine && t.mine && (
                    <div className="flex flex-wrap gap-2 pt-1">
                      <Button size="sm" variant="primary" disabled={busy} onClick={() => void run(() => book.decide(c.id, t.team_id, "approve"))}>Approve for {t.name}</Button>
                      <Button size="sm" disabled={busy} onClick={() => setAsking({ team: t, decision: "changes" })}>Ask for changes</Button>
                      <Button size="sm" variant="danger" disabled={busy} onClick={() => setAsking({ team: t, decision: "reject" })}>Reject</Button>
                    </div>)}
                </li>))}
            </ul>
            {inReview && c.mine && <p className="px-4 pb-3 text-xs text-ink-muted">You asked for this change, so another person decides it.</p>}
            {inReview && !c.mine && mineToDecide.length === 0 && c.pending.length > 0 && <p className="px-4 pb-3 text-xs text-ink-muted">Waiting for {c.pending.join(", ")}. You are not on a team that still has to answer.</p>}
            {asking && (
              <form className="space-y-2 border-t border-line p-4" aria-label={asking.decision === "reject" ? "Reject with a reason" : "Ask for changes"}
                onSubmit={(e) => { e.preventDefault(); if (why.trim()) void run(() => book.decide(c.id, asking.team.team_id, asking.decision, why)); }}>
                <Field label={asking.decision === "reject" ? `Why does ${asking.team.name} reject it?` : "What should change?"}>
                  <textarea aria-label="Reason" value={why} onChange={(e) => setWhy(e.target.value)} rows={3} maxLength={2000} autoFocus
                    className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" />
                </Field>
                <div className="flex gap-2"><Button type="submit" variant={asking.decision === "reject" ? "danger" : "primary"} disabled={busy || !why.trim()}>{asking.decision === "reject" ? "Reject" : "Ask for changes"}</Button><Button type="button" variant="ghost" onClick={() => setAsking(null)}>Cancel</Button></div>
              </form>)}
          </Card>
          {c.mine && ["draft", "changes_requested"].includes(c.status) && (
            <Card><div className="space-y-2 p-4"><p className="text-sm text-ink">{c.status === "draft" ? "This is still a draft." : "A team asked for changes. Update the proposal, then send it again."}</p>
              <Button variant="primary" disabled={busy || !c.reason.trim()} onClick={() => void run(() => book.submit(c.id))}>{c.status === "draft" ? "Send for approval" : "Send again"}</Button>
              {!c.reason.trim() && <p className="text-xs text-ink-muted">Add a reason first.</p>}</div></Card>)}
          {c.mine && ["draft", "in_review", "changes_requested"].includes(c.status) && <Button variant="ghost" disabled={busy} onClick={() => void run(() => book.withdraw(c.id))}>Withdraw this request</Button>}
          {c.status === "published" && <Card><p className="p-4 text-sm text-ink">Published as version {c.published_version} on {whenText(c.published_at)}. {c.page_id && <Link className="font-medium text-accent-strong hover:underline" href={`/book/${enc(c.page_id)}`}>Open the page</Link>}</p></Card>}
          {c.status === "approved" && <Card><p className="p-4 text-sm text-ink">Every team approved. It publishes on {c.effective_on}.</p></Card>}
          {c.status === "rejected" && <Card><p className="p-4 text-sm text-ink">Rejected: {c.closed_reason}. Nothing was published.</p></Card>}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        </aside>
      </div>
    </div>
  );
}
