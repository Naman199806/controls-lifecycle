"use client";
/** Meeting mode (brief 212): the review full screen, one section per screen, arrow keys to move, Esc to leave. The last
 *  screen takes action items: each becomes a ticket on this line with an owner (required) and a due date. Big targets
 *  so it works on a TV with a remote and on a phone. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { ME, usePeople, useTickets } from "@/features/tickets/store";
import { SECTION_TITLE, actionTicket, statusBadges, stepScreen, typingTarget, validateAction } from "./logic";
import { BookSection, ChangedCard, FixesSection, LossesSection, ProjectsSection, SummarySection, TicketsSection, TrustNotice } from "./sections";
import { SECTION_KEYS, type Review, type SectionKey } from "./types";

interface Made { id: string; number: string; title: string; owner: string }

function Actions({ r, made, onMade }: { r: Review; made: Made[]; onMade: (m: Made) => void }) {
  const people = usePeople();
  const { create } = useTickets();
  const [title, setTitle] = useState("");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    const person = people.find((p) => p.id === owner) ?? null;
    const draft = { title, owner: person, due_on: due };
    const bad = validateAction(draft);
    if (bad) { setError(bad); return; }
    setBusy(true); setError("");
    try {
      const t = await create(actionTicket(r, draft));
      onMade({ id: t.id, number: t.number, title: t.title, owner: person!.name });
      setTitle(""); setDue("");
    } catch (e) { setError(e instanceof Error ? e.message : "The ticket could not be made."); }
    finally { setBusy(false); }
  };
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <form className="space-y-3" aria-label="Add an action item" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <Field label="What has to happen?"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} className="h-11" placeholder="e.g. Replace the infeed sensor" /></Field>
        <Field label="Owner (required)" hint="One person accountable.">
          <Select value={owner} onChange={(e) => setOwner(e.target.value)} className="h-11" aria-required>
            <option value="">Pick an owner…</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}{p.id === ME.id ? " (you)" : ""}</option>)}
          </Select>
        </Field>
        <Field label="Due"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} className="h-11" /></Field>
        {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
        <Button type="submit" variant="primary" disabled={busy} className="h-11">{busy ? "Adding…" : "Add action item"}</Button>
      </form>
      <div>
        <h3 className="text-sm font-semibold text-ink">Made in this meeting</h3>
        {made.length === 0 ? <p className="mt-1 text-sm text-ink-muted">Nothing yet. Each action item becomes a ticket on {r.line_name}.</p> : (
          <ul className="mt-1 space-y-1" aria-label="Action items made">
            {made.map((m) => <li key={m.id} data-action className="rounded-md border border-line px-3 py-2 text-sm"><a href={`/tickets/${encodeURIComponent(m.id)}`} className="font-medium underline-offset-2 hover:underline">{m.number}</a> {m.title} <span className="text-ink-muted">· {m.owner}</span></li>)}
          </ul>
        )}
      </div>
    </div>
  );
}

function Screen({ k, r, made, onMade }: { k: SectionKey; r: Review; made: Made[]; onMade: (m: Made) => void }) {
  switch (k) {
    case "summary": return <SummarySection r={r} />;
    case "losses": return <LossesSection r={r} />;
    case "fixes": return <FixesSection r={r} />;
    case "tickets": return <TicketsSection r={r} />;
    case "projects": return <ProjectsSection r={r} />;
    case "book": return <BookSection r={r} />;
    case "actions": return <Actions r={r} made={made} onMade={onMade} />;
  }
}

export function MeetingMode({ review, onExit }: { review: Review; onExit: () => void }) {
  const [i, setI] = useState(0);
  const [made, setMade] = useState<Made[]>([]);
  const root = useRef<HTMLDivElement>(null);
  const n = SECTION_KEYS.length;
  const go = useCallback((to: number) => setI(Math.max(0, Math.min(n - 1, to))), [n]);
  useEffect(() => {
    root.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { onExit(); return; }
      if (typingTarget(e.target as HTMLElement | null) || e.metaKey || e.ctrlKey || e.altKey) return;
      if ((e.key === " " ) && (e.target as HTMLElement | null)?.tagName === "BUTTON") return;
      const to = stepScreen(i, e.key, n);
      if (to == null) return;
      e.preventDefault();
      setI(to);
    };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [i, n, onExit]);
  const key = SECTION_KEYS[i];
  const r = review.report;
  return (
    <div ref={root} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Weekly review meeting" data-testid="meeting"
      className="fixed inset-0 z-50 flex flex-col bg-canvas outline-none print:hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface px-4 py-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-ink">{r.line_name} · {r.week.label} <span className="font-normal text-ink-muted">({r.week.monday} to {r.week.sunday})</span></p>
          <p className="flex flex-wrap gap-1 text-xs">{statusBadges(review).filter((b) => b.key === "sample" || b.key === "untrusted" || b.key === "frozen").map((b) => <span key={b.key} className={b.key === "untrusted" ? "font-semibold text-danger" : "text-ink-muted"}>{b.label}</span>)}</p>
        </div>
        <Button onClick={onExit} className="h-11 md:h-9" aria-label="Leave meeting mode">Leave (Esc)</Button>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-8">
        <div className="mx-auto max-w-5xl space-y-4">
          <p data-testid="meeting-step" className="text-xs font-medium uppercase tracking-wide text-ink-muted">Screen {i + 1} of {n}</p>
          <h1 className="text-2xl font-semibold text-ink sm:text-4xl">{SECTION_TITLE[key]}</h1>
          {key !== "actions" && key !== "tickets" && key !== "projects" && key !== "book" && <TrustNotice r={review} />}
          {key === "summary" && <ChangedCard r={review} />}
          <section aria-label={SECTION_TITLE[key]}><Screen k={key} r={review} made={made} onMade={(m) => setMade((p) => [...p, m])} /></section>
        </div>
      </main>
      <nav aria-label="Meeting screens" className="flex items-center justify-between gap-3 border-t border-line bg-surface px-4 py-3">
        <Button onClick={() => go(i - 1)} disabled={i === 0} className="h-12 min-w-24" aria-label="Previous screen">← Back</Button>
        <ol className="hidden flex-wrap justify-center gap-1.5 sm:flex" aria-label="Screens">
          {SECTION_KEYS.map((k, j) => <li key={k}><button type="button" onClick={() => go(j)} aria-label={`Go to ${SECTION_TITLE[k]}`} aria-current={j === i ? "step" : undefined} className={`h-3 w-8 rounded-full ${j === i ? "bg-accent-strong" : "bg-line-strong"}`} /></li>)}
        </ol>
        <Button onClick={() => go(i + 1)} disabled={i === n - 1} variant="primary" className="h-12 min-w-24" aria-label="Next screen">Next →</Button>
      </nav>
    </div>
  );
}
