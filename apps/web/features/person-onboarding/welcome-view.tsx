"use client";
/**
 * /welcome (brief 228): at most five steps, each skippable and resumable. Sign in, confirm your patch, one real action of
 * your department on real data, your numbers, and the goals your manager proposed (nothing at all when there are none).
 * One column with 44 px targets, so it works on the floor phone. Read-only toward plant systems.
 */
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, Field, Input, PageHeader, Skeleton } from "@/components/ui/primitives";
import * as api from "./api";
import { setupCounts } from "./logic";
import { setWelcomeOpen } from "./resume-banner";
import type { Overview, PatchItem, StepKey } from "./types";

const TAP = "min-h-11";
type Run = (p: () => Promise<Overview>) => Promise<boolean>;
interface Props { data: Overview; run: Run; busy: boolean }

function Skip({ step, run, busy }: { step: StepKey; run: Run; busy: boolean }) {
  return <Button variant="ghost" className={TAP} disabled={busy} onClick={() => run(() => api.skipStep(step))}>Skip for now</Button>;
}

function Patch({ data, run, busy }: Props) {
  const [wrong, setWrong] = useState<PatchItem | "missing" | null>(null);
  const [note, setNote] = useState("");
  const item = wrong && wrong !== "missing" ? wrong : null;
  return (
    <div className="space-y-3">
      {data.patch.length === 0 && <p className="text-sm text-ink-muted">Nothing is filled in for you yet.</p>}
      <ul className="divide-y divide-line rounded-md border border-line">
        {data.patch.map((p) => (
          <li key={`${p.kind}-${p.target_id}`} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
            <span className="text-sm text-ink"><span className="capitalize text-ink-muted">{p.kind}</span> {p.label}</span>
            <Button variant="ghost" className={TAP} onClick={() => setWrong(p)} aria-label={`This is wrong: ${p.label}`}>This is wrong</Button>
          </li>
        ))}
      </ul>
      {data.open_requests > 0 && <p role="status" className="text-sm text-ink-muted">Sent to your admin. Your patch stays as it is until they change it.</p>}
      {wrong ? (
        <form className="space-y-2" onSubmit={async (e) => {
          e.preventDefault();
          if (!note.trim()) return;
          const ok = await run(() => api.requestChange({ kind: item?.kind ?? "line", note: note.trim(), target_id: item?.target_id, target_label: item?.label }));
          if (ok) { setWrong(null); setNote(""); }
        }}>
          <Field label={item ? `What is wrong about ${item.label}?` : "What is missing?"}>
            <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required className={TAP} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" className={TAP} disabled={busy}>Ask the admin</Button>
            <Button type="button" variant="ghost" className={TAP} onClick={() => setWrong(null)}>Cancel</Button>
          </div>
        </form>
      ) : <Button variant="ghost" className={TAP} onClick={() => setWrong("missing")}>Something is missing</Button>}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" className={TAP} disabled={busy} onClick={() => run(api.confirmPatch)}>This is my patch</Button>
        <Skip step="patch" run={run} busy={busy} />
      </div>
    </div>
  );
}

function ActionStep({ data, run, busy }: Props) {
  const a = data.action!;
  const [note, setNote] = useState("");
  const [product, setProduct] = useState("");
  const launch = a.department_key === "npi";
  return (
    <div className="space-y-3">
      <p className="text-base font-semibold text-ink">{a.title}</p>
      <p className="text-sm text-ink-muted">{a.body}</p>
      {a.sample && <Badge tone="accent">Sample line</Badge>}
      {a.detail && <p className="text-sm text-ink" data-testid="action-detail">{a.detail}</p>}
      {data.templates.map((t) => (
        <details key={t.key} className="rounded-md border border-line px-3 py-2">
          <summary className="cursor-pointer py-1 text-sm font-medium text-ink">Your template: {t.title}</summary>
          {t.sections.map((s) => (
            <div key={s.title} className="mt-2 text-sm">
              <p className="font-medium text-ink">{s.title}</p>
              <ul className="list-disc pl-5 text-ink-muted">{(s.items ?? []).map((i) => <li key={i}>{i}</li>)}</ul>
            </div>
          ))}
        </details>
      ))}
      {launch ? (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (product.trim()) void run(() => api.startLaunch(product.trim(), data.name || "Me")); }}>
          <Field label="Product or launch name"><Input value={product} onChange={(e) => setProduct(e.target.value)} maxLength={120} required className={TAP} /></Field>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" className={TAP} disabled={busy}>Start the launch</Button>
            <Skip step="action" run={run} busy={busy} />
          </div>
        </form>
      ) : (
        <>
          <ButtonLink href={a.href} variant="primary" className={TAP}>{a.cta}</ButtonLink>
          {a.confirm ? (
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void run(() => api.confirmAction(a.sample ? "" : note.trim())); }}>
              {!a.sample && (
                <Field label={a.department_key === "controls" ? "Which gap did you fix?" : "Which department did you review?"}>
                  <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required className={TAP} />
                </Field>
              )}
              <div className="flex flex-wrap gap-2">
                <Button type="submit" className={TAP} disabled={busy}>{a.confirm}</Button>
                <Skip step="action" run={run} busy={busy} />
              </div>
            </form>
          ) : (
            <div className="space-y-2">
              <p className="text-sm text-ink-muted">This step ticks itself when the plant&apos;s records show it.</p>
              <div className="flex flex-wrap gap-2">
                <Button className={TAP} disabled={busy} onClick={() => run(api.checkAction)}>I did it, check again</Button>
                <Skip step="action" run={run} busy={busy} />
              </div>
            </div>
          )}
        </>
      )}
      {a.sample && <p className="text-sm"><Link className="text-accent-strong underline" href="/add-data">Add your plant&apos;s first data</Link></p>}
    </div>
  );
}

function Numbers({ data, run, busy }: Props) {
  return (
    <div className="space-y-3">
      <ul className="divide-y divide-line rounded-md border border-line">
        {data.numbers.map((n) => (
          <li key={n.key} className="px-3 py-2" data-kpi={n.key}>
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-sm font-medium text-ink">{n.name}</span>
              <span className="text-sm tabular-nums text-ink">{n.value === null ? "no data yet" : `${n.value} ${n.unit}`.trim()}</span>
            </div>
            {n.value === null && (
              <p className="text-xs text-ink-muted">{n.feed_hint} {n.feed_href && <Link className="text-accent-strong underline" href={n.feed_href}>Connect</Link>}</p>
            )}
          </li>
        ))}
        {data.numbers.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">No numbers are yours yet.</li>}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" className={TAP} disabled={busy} onClick={() => run(api.seeNumbers)}>Got it</Button>
        <Skip step="numbers" run={run} busy={busy} />
      </div>
    </div>
  );
}

function Goals({ data, run, busy }: Props) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  return (
    <div className="space-y-3">
      {data.goals.map((g) => {
        const note = notes[g.id] ?? "";
        return (
          <div key={g.id} className="space-y-2 rounded-md border border-line px-3 py-3">
            <p className="text-sm font-medium text-ink">{g.title}</p>
            <p className="text-sm text-ink-muted">From {g.baseline} to {g.target} {g.unit} by {g.due}</p>
            <Field label="Reply (needed to send it back)"><Input value={note} onChange={(e) => setNotes({ ...notes, [g.id]: e.target.value })} maxLength={2000} className={TAP} /></Field>
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" className={TAP} disabled={busy} onClick={() => run(() => api.replyToGoal(g.id, true, note.trim()))}>Accept</Button>
              <Button className={TAP} disabled={busy || !note.trim()} onClick={() => run(() => api.replyToGoal(g.id, false, note.trim()))}>Send back</Button>
            </div>
          </div>
        );
      })}
      <Skip step="goals" run={run} busy={busy} />
    </div>
  );
}

const BODIES: Record<string, (p: Props) => React.ReactNode> = {
  patch: (p) => <Patch {...p} />, action: (p) => <ActionStep {...p} />, numbers: (p) => <Numbers {...p} />, goals: (p) => <Goals {...p} />,
};

function Champion({ data }: { data: Overview }) {
  return (
    <>
      {(data.champion ?? []).map((c) => {
        const n = setupCounts(c.people);
        return (
          <Card key={`${c.plant_id}-${c.department_key}`} data-testid="champion">
            <CardHeader title={`You are the champion: ${c.department}, ${c.plant}`}
              subtitle={`${n.signedIn} of ${n.total} signed in, ${n.step3} did their first real step.`} />
            <ol className="list-decimal space-y-1 px-8 py-3 text-sm text-ink">
              <li><Link className="text-accent-strong underline" href="/welcome/setup">Check your department&apos;s template</Link></li>
              <li>Do your own steps below</li>
              <li>Help whoever has not started</li>
            </ol>
            <ul className="divide-y divide-line border-t border-line text-sm">
              {c.people.map((p) => (
                <li key={p.person_id} className="flex justify-between gap-3 px-4 py-2">
                  <span className="text-ink">{p.name}</span>
                  <span className="text-ink-muted">{p.step3 ? "First step done" : p.signed_in ? "Signed in" : p.invited ? "Invited" : "Not invited"}</span>
                </li>
              ))}
            </ul>
          </Card>
        );
      })}
    </>
  );
}

export function WelcomeView() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api.getOverview().then((d) => { if (live) setData(d); }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, []);

  const run = useCallback<Run>(async (p) => {
    setBusy(true); setError(null);
    try { setData(await p()); return true; }
    catch (e) { setError(e); return false; }
    finally { setBusy(false); }
  }, []);

  useEffect(() => { if (data) setWelcomeOpen(!!data.current); }, [data]);

  if (!data) return error ? <ErrorNotice error={error} /> : <Skeleton className="h-64 w-full" />;
  const props: Props = { data, run, busy };
  const finished = data.in_chart && !data.current;
  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-8">
      <PageHeader title={data.name ? `Welcome, ${data.name}` : "Welcome"}
        description={data.invite_reason ?? [data.title, data.department].filter(Boolean).join(", ")} />
      {error != null && <ErrorNotice error={error} />}
      {!data.in_chart && (
        <Card className="px-4 py-4 text-sm text-ink">You are signed in, but you are not in the org chart yet. Ask your admin to add you; then this page fills itself in.</Card>
      )}
      <Champion data={data} />
      <ol className="space-y-3" aria-label="Your steps">
        {data.steps.map((s, i) => (
          <li key={s.key} data-step={s.key} data-status={s.status}>
            <Card>
              <div className="flex items-center gap-3 px-4 py-3">
                <span aria-hidden className={cx("flex size-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
                  s.status === "done" ? "border-success bg-success text-white" : "border-line-strong text-ink-muted")}>{s.status === "done" ? "✓" : i + 1}</span>
                <h2 className="flex-1 text-sm font-semibold text-ink">{s.label}</h2>
                {s.status === "skipped"
                  ? <Button variant="ghost" className={TAP} disabled={busy} onClick={() => run(() => api.skipStep(s.key as StepKey, false))} aria-label={`Resume ${s.label}`}>Resume</Button>
                  : <span className="text-xs text-ink-muted">{s.status === "done" ? "Done" : s.status === "current" ? "Now" : "Next"}</span>}
              </div>
              {s.status === "current" && BODIES[s.key] && <div className="border-t border-line px-4 py-3">{BODIES[s.key](props)}</div>}
            </Card>
          </li>
        ))}
      </ol>
      {finished && (
        <Card className="space-y-3 px-4 py-4">
          <p role="status" className="text-sm text-ink">{data.steps.some((s) => s.status === "skipped") ? "You can come back to the skipped steps any time." : "You are set up."}</p>
          <ButtonLink href="/" variant="primary" className={TAP}>Go to Home</ButtonLink>
        </Card>
      )}
    </div>
  );
}
