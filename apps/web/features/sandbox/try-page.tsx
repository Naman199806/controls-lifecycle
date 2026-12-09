"use client";
/** /try (brief 127): a private copy of "Riverside Packaging, Line 2" (fictional, messy on purpose). One click, no
 *  signup, nothing connected. A guided path (fault -> fix -> no spare -> cockpit) where every claim is cited, and
 *  visitors can click anywhere. Sandboxes delete themselves after 24 hours; a counter shows when. */
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, Input, Skeleton, Stat } from "@/components/ui/primitives";
import { SandboxExpired, ask, createSandbox, getCockpit, getSession, getStep, storedToken } from "./api";
import { STEP_LABEL, STEP_ORDER, citationLabel, countdown, qtyLabel } from "./logic";
import type { AskResult, Cockpit, SandboxSession, Step, StepId } from "./types";

function Counter({ session }: { session: SandboxSession }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);
  const left = Math.max(0, Math.floor((new Date(session.expires_at).getTime() - now) / 1000));
  return (
    <p role="timer" aria-label="Sandbox expiry" className="text-sm text-ink-muted">
      <Badge tone={left > 0 ? "info" : "danger"}>{countdown(left)}</Badge>{" "}
      This sandbox and everything in it deletes itself at {new Date(session.expires_at).toLocaleString()}.
    </p>
  );
}

function StepView({ step }: { step: Step }) {
  return (
    <Card aria-label={step.title}>
      <CardHeader title={step.headline} subtitle={step.title} />
      <p className="px-4 pb-3 text-sm text-ink">{step.body}</p>
      {step.spare && (
        <div className="mx-4 mb-3 rounded-md bg-surface-sunken px-3 py-2 text-sm">
          <span className="font-mono">{step.spare.catalog}</span>{" "}
          <Badge tone={step.spare.on_hand === 0 ? "danger" : "success"}>{step.spare.on_hand} on hand</Badge>{" "}
          <Badge tone="neutral">{step.spare.lifecycle}</Badge>
          <ul className="mt-2 space-y-1 text-ink-muted">
            {step.spare.rows.map((r) => (
              <li key={r.row}>Sheet row {r.row}: <span className="font-mono">{r.raw_catalog}</span> · qty {qtyLabel(r.qty)} · {r.bin}</li>
            ))}
          </ul>
        </div>
      )}
      {step.citations.length > 0 && (
        <ul aria-label="Sources" className="divide-y divide-line border-t border-line">
          {step.citations.map((c) => (
            <li key={c.label + c.locator} className="px-4 py-2.5">
              <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">{c.label} · <span className="font-mono normal-case">{citationLabel(c)}</span></p>
              {c.quote && <p className="mt-0.5 text-sm text-ink">“{c.quote}”</p>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function CockpitView({ c }: { c: Cockpit }) {
  const n = c.counts;
  return (
    <Card aria-label="Cockpit">
      <CardHeader title={`${c.plant}, ${c.line}`} subtitle="What the messy import found" />
      <div className="grid grid-cols-2 gap-3 px-4 pb-3 md:grid-cols-4">
        <Stat label="Spare rows read" value={n.spare_rows} />
        <Stat label="Rows cleaned up" value={n.rows_cleaned_up} tone="accent" />
        <Stat label="Parts with no spare" value={n.parts_with_no_spare} tone="danger" />
        <Stat label="Discontinued" value={n.discontinued_parts} tone="danger" />
      </div>
      <ul className="divide-y divide-line border-t border-line">
        {c.machines.map((m) => (
          <li key={m.name} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <span className="font-medium">{m.name}</span>
            <span className="text-ink-muted">{m.open_issue ?? "Nothing open"}</span>
          </li>
        ))}
      </ul>
      <div className="border-t border-line px-4 py-3">
        <h3 className="text-sm font-semibold">Cleaned up for you</h3>
        <ul className="mt-1 list-disc pl-5 text-ink-muted">{c.cleanup_notes.map((x) => <li key={x}>{x}</li>)}</ul>
        <h3 className="mt-3 text-sm font-semibold">Needs a person</h3>
        <ul className="mt-1 list-disc pl-5 text-ink-muted">{c.open_questions.map((x) => <li key={x}>{x}</li>)}</ul>
      </div>
    </Card>
  );
}

function AskBox({ left, onAsked }: { left: number; onAsked: (r: AskResult) => void }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<AskResult | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const go = async () => {
    if (!q.trim()) return;
    try { const r = await ask(q); setRes(r); setErr(null); onAsked(r); } catch (e) { setErr(e); }
  };
  return (
    <Card aria-label="Ask about this line">
      <CardHeader title="Ask about this line" subtitle={`Sample answers only · ${left} questions left`} />
      <form className="flex flex-col gap-2 px-4 pb-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); void go(); }}>
        <Input aria-label="Your question" required placeholder="Why did Drive 3 fault?" value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} />
        <Button type="submit" disabled={left <= 0}>Ask</Button>
      </form>
      {res && <p role="status" className="mx-4 mb-3 rounded-md bg-surface-sunken px-3 py-2 text-sm">{res.answer} <span className="text-ink-muted">{res.note}</span></p>}
      {err ? <div className="px-4 pb-3"><ErrorNotice error={err} /></div> : null}
    </Card>
  );
}

function Sandbox({ initial, onExpired }: { initial: SandboxSession; onExpired: () => void }) {
  const [session, setSession] = useState(initial);
  const [active, setActive] = useState<StepId>("fault");
  const [step, setStep] = useState<Step | null>(null);
  const [cockpit, setCockpit] = useState<Cockpit | null>(null);
  const [error, setError] = useState<unknown>(null);

  const open = useCallback(async (id: StepId) => {
    setActive(id);
    setError(null);
    try {
      if (id === "cockpit") { setCockpit(await getCockpit()); setStep(await getStep(id)); } else setStep(await getStep(id));
      setSession(await getSession());
    } catch (e) { if (e instanceof SandboxExpired) onExpired(); else setError(e); }
  }, [onExpired]);
  useEffect(() => {
    let live = true;
    getStep("fault").then((st) => { if (live) setStep(st); }, (e) => { if (!live) return; if (e instanceof SandboxExpired) onExpired(); else setError(e); });
    return () => { live = false; };
  }, [onExpired]);

  return (
    <div className="space-y-4">
      <Counter session={session} />
      <nav aria-label="Guided path" className="flex flex-wrap gap-2">
        {STEP_ORDER.map((id, i) => (
          <Button key={id} size="sm" variant={active === id ? "primary" : "secondary"} aria-current={active === id ? "step" : undefined} onClick={() => void open(id)}>
            {i + 1}. {STEP_LABEL[id]}{session.visited.includes(id) && active !== id ? " ✓" : ""}
          </Button>
        ))}
      </nav>
      {error ? <ErrorNotice error={error} /> : null}
      {!step ? <Skeleton className="h-40 w-full" /> : active === "cockpit" && cockpit ? <CockpitView c={cockpit} /> : <StepView step={step} />}
      {step?.next && <Button variant="primary" onClick={() => void open(step.next as StepId)}>Next: {STEP_LABEL[step.next]}</Button>}
      <AskBox left={session.asks_left} onAsked={(r) => setSession((s) => ({ ...s, asks_left: r.asks_left }))} />
    </div>
  );
}

export default function TryPage() {
  const [session, setSession] = useState<SandboxSession | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  const start = useCallback(async () => {
    setBusy(true); setError(null); setNote(null);
    try { setSession(await createSandbox()); } catch (e) { setError(e); } finally { setBusy(false); }
  }, []);
  useEffect(() => { if (storedToken()) getSession().then(setSession, () => undefined); }, []);

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
      <header>
        <p className="text-xs font-semibold uppercase tracking-wide text-accent-strong">Racklore AI · try it</p>
        <h1 className="mt-1 text-xl font-semibold">Try it in five minutes</h1>
        <p className="mt-1 text-ink-muted">
          A made-up plant with the kind of files you really have: odd PLC tags, a spares sheet full of typos, free-text
          work orders. No signup. Nothing connects to anything; this is read-only sample data.
        </p>
      </header>
      {!session ? (
        <Card aria-label="Start">
          <CardHeader title="Riverside Packaging, Line 2" subtitle="Fictional. Your own private copy, deleted after 24 hours." />
          <div className="flex flex-wrap items-center gap-3 px-4 pb-4">
            <Button variant="primary" disabled={busy} onClick={() => void start()}>{busy ? "Opening…" : "Open the sandbox"}</Button>
            <span className="text-sm text-ink-muted">No cookies, no tracking.</span>
          </div>
          {error ? <div className="px-4 pb-3"><ErrorNotice error={error} /></div> : null}
          {note && <p role="status" className="px-4 pb-3 text-sm text-ink-muted">{note}</p>}
        </Card>
      ) : (
        <Sandbox initial={session} onExpired={() => { setSession(null); setNote("That sandbox expired. Open a new one."); }} />
      )}
      <Card aria-label="Try your own files">
        <CardHeader title="Then try your own files" subtitle="A files-only trial that connects to nothing" />
        <p className="px-4 pb-3 text-sm text-ink">
          Upload your own exports into a trial workspace. It has no collector, no live connection and no network access
          to your plant, so there is nothing for IT to open up. A one-paragraph statement for IT is in the security pack.
        </p>
        <div className="px-4 pb-4"><ButtonLink href="/login" variant="primary">Sign up for the files-only trial</ButtonLink></div>
      </Card>
    </main>
  );
}
