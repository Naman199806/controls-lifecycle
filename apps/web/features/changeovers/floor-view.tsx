"use client";
/** The floor screen (brief 216): start a changeover, tap each step as it is done, finish. Works with no signal: taps
 *  wait on the phone and are sent later. /floor/changeover?l=<line>. */
import { BarePage } from "@/components/shell/bare-page";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx, Field, Input } from "@/components/ui/primitives";
import { getLine, listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { translator } from "@/lib/i18n";
import { currentLocale, useT } from "@/lib/i18n/use-locale";
import { BigButton, BigLink } from "../floor/ui";
import { changeovers, isSampleMode } from "./api";
import { applyOps, mins, pairLabel, tickedMinutes, type Queued } from "./logic";
import { discardOp, queueOp, useChangeoverOutbox } from "./outbox";
import { HoldButton } from "../floor/glove-ui";
import type { Floor, Run } from "./types";

const uuid = () => crypto.randomUUID();
const CACHE = "racklore.changeover.floor.";

/** The last floor data of a line is kept on the phone, so the screen opens with no signal. */
async function loadFloor(lineId: string): Promise<Floor> {
  try {
    const name = isSampleMode() ? (await getLine(lineId).then((l) => l.name, () => translator(currentLocale())("changeover.line"))) : "";
    const f = await changeovers.floor(lineId, name);
    try { window.localStorage.setItem(CACHE + lineId, JSON.stringify(f)); } catch { /* memory only */ }
    return f;
  } catch (e) {
    const kept = window.localStorage.getItem(CACHE + lineId);
    if (kept) return JSON.parse(kept) as Floor;
    throw e;
  }
}

function Choose() {
  const { t } = useT();
  const lines = useLoad(async () => (await Promise.all((await listPlants()).map((p) => listLines(p.id)))).flat(), []);
  return (
    <div className="space-y-3" data-testid="changeover-choose">
      <h1 className="text-2xl font-bold text-ink">{t("changeover.title")}</h1>
      <p className="text-base text-ink-muted">{t("changeover.which_line")}</p>
      {lines.error != null && <ErrorNotice error={lines.error} />}
      <ul className="space-y-2">
        {(lines.data ?? []).map((l) => <li key={l.id}><BigLink href={`/floor/changeover?l=${encodeURIComponent(l.id)}`} className="w-full justify-start">{l.name}</BigLink></li>)}
      </ul>
      <BigLink href="/floor">{t("changeover.back_home")}</BigLink>
    </div>
  );
}

function Running({ run, add }: { run: Run; add: (o: Partial<Queued> & Pick<Queued, "op" | "run_id">) => void }) {
  const { t } = useT();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 15000); return () => window.clearInterval(timer); }, []);
  const took = tickedMinutes(run);
  const running = Math.max(0, Math.floor((now - Date.parse(run.started_at)) / 60000));
  return (
    <section className="space-y-3 rounded-lg border-2 border-ink/70 bg-surface p-3" data-testid="changeover-run" aria-label={t("changeover.aria", { pair: pairLabel(run, t) })}>
      <div>
        <h2 className="text-xl font-bold text-ink">{pairLabel(run, t)}</h2>
        <p className="text-base text-ink-muted">{t(run.planned_minutes ? "changeover.running_planned" : "changeover.running", { running, planned: run.planned_minutes ?? 0, done: Object.keys(run.done).length, total: run.steps.length })}</p>
      </div>
      {run.steps.length === 0 && <p className="text-base text-ink-muted">{t("changeover.no_steps")}</p>}
      <ul className="space-y-2">
        {run.steps.map((s) => {
          const done = !!run.done[s.id];
          return (
            <li key={s.id}>
              <button type="button" data-testid="changeover-step" aria-pressed={done}
                onClick={() => add({ op: done ? "undo" : "step", run_id: run.run_id, step_id: s.id })}
                className={cx("flex min-h-[64px] w-full items-center justify-between gap-3 rounded-lg border-2 px-3 py-2 text-left text-lg font-semibold focus-visible:outline-3 focus-visible:outline-accent",
                  done ? "border-transparent bg-accent text-accent-ink" : "border-ink/70 bg-surface text-ink")}>
                <span>{done ? "✓ " : ""}{s.name}<span className="block text-sm font-normal">{s.target_minutes ? t("changeover.target", { kind: t(s.kind === "external" ? "changeover.external" : "changeover.internal"), n: s.target_minutes }) : t(s.kind === "external" ? "changeover.external" : "changeover.internal")}</span></span>
                <span className="shrink-0 text-base">{done ? (took[s.id] == null ? t("changeover.done_early") : mins(took[s.id], t)) : t("changeover.tap_done")}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <BigButton tone="primary" className="w-full" onClick={() => add({ op: "finish", run_id: run.run_id })}>{t("changeover.finish")}</BigButton>
    </section>
  );
}

function LineFloor({ lineId }: { lineId: string }) {
  const { t } = useT();
  const { queue, waiting, sentCount } = useChangeoverOutbox();
  const floor = useLoad(() => loadFloor(lineId), [lineId, sentCount]);
  // Ops already sent but not yet in the reloaded floor data are kept here, so a tick never flickers away.
  const [mine, setMine] = useState<Queued[]>([]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  // Once the server has answered with everything sent, its data is the truth (another phone may have finished a run).
  const [seenData, setSeenData] = useState<Floor | null>(null);
  if (floor.data !== seenData && queue.length === 0) { setSeenData(floor.data); setMine([]); }
  if (floor.error != null && !floor.data) return <ErrorNotice error={floor.error} />;
  if (!floor.data) return <p role="status">{t("changeover.loading")}</p>;
  const data = floor.data;
  const seen = new Set(queue.map((x) => x.client_id));
  const runs = applyOps(data, [...mine.filter((x) => !seen.has(x.client_id)), ...queue]);
  const add = (o: Partial<Queued> & Pick<Queued, "op" | "run_id">) => {
    const op: Queued = { client_id: uuid(), line_id: lineId, at: new Date().toISOString(), from_product: "", to_product: "", ...o };
    setMine((m) => [...m, op]);
    queueOp(op);
  };
  const bad = queue.filter((x) => x.error && x.line_id === lineId);
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-ink">{data.line_name ? t("changeover.title_line", { line: data.line_name }) : t("changeover.title")}</h1>
      <p role="status" data-testid="changeover-sync" className={cx("rounded-lg border-2 px-3 py-2 text-base font-semibold", waiting.length ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted")}>
        {waiting.length ? t("changeover.waiting", { n: waiting.length }) : t("changeover.all_sent")}
      </p>
      {bad.map((x) => (
        <div key={x.client_id} role="alert" className="rounded-lg border-2 border-danger px-3 py-2 text-base">
          {t("changeover.not_saved", { error: x.error ?? "" })} <HoldButton data-testid="discard-hold" onConfirm={() => discardOp(x.client_id)}>{t("changeover.discard")}</HoldButton>
        </div>
      ))}
      {runs.map((r) => <Running key={r.run_id} run={r} add={add} />)}
      <section className="space-y-3 rounded-lg border-2 border-line bg-surface p-3" aria-label={t("changeover.start_heading")}>
        <h2 className="text-lg font-bold text-ink">{t("changeover.start_heading")}</h2>
        <datalist id="changeover-products">{data.products.map((p) => <option key={p} value={p} />)}</datalist>
        <Field label={t("changeover.from")}><Input className="min-h-12 text-lg" list="changeover-products" value={from} maxLength={120} onChange={(e) => setFrom(e.target.value)} /></Field>
        <Field label={t("changeover.to")}><Input className="min-h-12 text-lg" list="changeover-products" value={to} maxLength={120} onChange={(e) => setTo(e.target.value)} /></Field>
        <BigButton tone={runs.length ? "secondary" : "primary"} className="w-full" disabled={!to.trim()}
          onClick={() => { add({ op: "start", run_id: uuid(), from_product: from.trim(), to_product: to.trim() }); setFrom(""); setTo(""); }}>{t("changeover.start")}</BigButton>
      </section>
      <p className="flex flex-wrap gap-4 text-base">
        <Link className="min-h-12 content-center underline" href="/floor">{t("changeover.floor_home")}</Link>
        <Link className="min-h-12 content-center underline" href={`/lines/${encodeURIComponent(lineId)}/changeovers`}>{t("changeover.log")}</Link>
      </p>
    </div>
  );
}

function Inner() {
  const line = useSearchParams().get("l");
  return <main data-bare-page className="min-h-screen bg-canvas px-4 py-4"><BarePage /><div className="mx-auto max-w-3xl">{line ? <LineFloor lineId={line} /> : <Choose />}</div></main>;
}

export function ChangeoverFloorPage() {
  return <ErrorBoundary><Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Inner /></Suspense></ErrorBoundary>;
}
