"use client";
/** What the belts of the 3D view are doing and why, in words (brief 341): the measured rates, and for every belt that
 *  cannot move which signal is missing. In a replay, the jump to the next stop and how a stop spread. */
import { Button, Card } from "@/components/ui/primitives";
import { replayEnd } from "../map-overlays/replay";
import type { MapOverlays } from "../map-overlays/use-overlays";
import { nextStop, perItem, SPREAD_RULE, spreadOf, whyWords, type Rate } from "./motion";
import type { MotionView } from "./use-motion";
import { RawKeptNote } from "../raw-kept/lazy";

const SHOWN = 4;
const HELD = {
  paused: "The belts are paused.",
  reduced: "Still, because this device asks for reduced motion. The measured rates are listed below.",
  weak: "Still on this device, to keep the view quick. The measured rates are listed below.",
  replay: "The replay is paused, so the belts stand.",
} as const;

const some = (names: string[]) => (names.length > SHOWN ? `${names.slice(0, SHOWN).join(", ")} and ${names.length - SHOWN} more` : names.join(", "));
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function MotionPanel({ motion }: { motion: MotionView }) {
  const { flow, held, names, tz } = motion;
  const clock = (ms: number) => new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: tz }).format(new Date(ms));
  const name = (id: string) => names.get(id) ?? "a machine";

  const feeders = [...new Set(flow?.belts.flatMap((b) => (b.from ? [b.from] : [])) ?? [])];
  const rate = (id: string): Rate => flow!.rates.get(id)!;
  const rates = feeders.flatMap((id) => { const r = rate(id); return r.perMin == null ? [] : [{ id, perMin: r.perMin }]; });
  const why = new Map<string, string[]>();
  for (const id of feeders) {
    const r = rate(id);
    if (r.perMin != null) continue;
    const words = capital(whyWords(r, clock));
    why.set(words, [...(why.get(words) ?? []), name(id)]);
  }
  const noLevel = (flow?.belts ?? []).filter((b) => b.capacity != null && b.share == null && b.from && b.to)
    .map((b) => `${name(b.from!)} to ${name(b.to!)}${b.level === "old" ? " (level is old)" : ""}`);
  const empty = (flow?.belts ?? []).filter((b) => b.state === "empty" && b.to).map((b) => `before ${name(b.to!)}`);
  const each = perItem(Math.max(0, ...(flow?.belts ?? []).map((b) => b.perMin)), motion.speed);

  const openRates = held === "reduced" || held === "weak";
  return (
    <Card data-motion-panel className="mb-3 px-4 py-2 text-sm text-ink">
      {motion.replayFrom && <RawKeptNote lineId={motion.lineId} since={motion.replayFrom} />}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p><span className="font-semibold">Belts. </span>
          {!flow ? <span role="status">{motion.error != null ? "The rates could not be read, so nothing moves." : "Reading the rates…"}</span>
            : !flow.belts.length ? "The published layout draws no product path, so nothing moves."
              : held ? <span data-held={held}>{HELD[held]}</span>
                : rates.length ? `Moving at measured rates. Each shape is ${each === 1 ? "1 product" : `${each} products`}.` : "No belt has a measured rate now."}
        </p>
        {!openRates && !!flow?.belts.length && (
          <Button size="sm" aria-pressed={motion.paused} onClick={() => motion.setPaused(!motion.paused)}>{motion.paused ? "Move belts" : "Pause belts"}</Button>
        )}
      </div>
      {motion.error != null && flow && <p role="alert" className="text-danger">The newest rates could not be read. Belts stop as their readings grow old.</p>}
      {why.size > 0 && (
        <ul data-still className="flex flex-wrap gap-x-4">
          {[...why].map(([words, who]) => <li key={words}><span className="font-semibold">{words}:</span> {some(who)}</li>)}
        </ul>
      )}
      {!!flow?.belts.length && (
        <details open={openRates}>
          <summary className="min-h-11 cursor-pointer content-center text-ink-muted">Measured rates and buffer levels</summary>
          <p data-rates>
            {rates.length
              ? `Measured good parts a minute: ${some(rates.map((r) => `${name(r.id)} ${Math.round(r.perMin)}`))}.`
              : "No belt has a measured rate now."}
          </p>
          {empty.length > 0 && <p data-empty-belts>Shown empty (starved, or the buffer reads 0): {some(empty)}.</p>}
          {noLevel.length > 0 && <p className="text-ink-muted" data-no-level>No buffer level: {some(noLevel)}.</p>}
        </details>
      )}
    </Card>
  );
}

export function ReplayStops({ o }: { o: MapOverlays }) {
  const replay = o.replaying ? o.replay : null;
  if (!replay?.shift) return null;
  const clock = (ms: number) => new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: replay.tz }).format(new Date(ms));
  const next = nextStop(replay, o.t), spread = spreadOf(replay, o.t);
  const after = (s: number) => (s < 90 ? `${s} s later` : `${Math.round(s / 60)} min later`);
  return (
    <Card data-replay-stops className="mb-3 space-y-1 px-4 py-2 text-sm text-ink">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!next} onClick={() => next && o.seek(next.at)}>Jump to the next stop</Button>
        <span className="text-ink-muted">{next ? `${next.name} at ${clock(next.at)}` : "No later stop in this shift."}</span>
      </div>
      {spread && (
        <div data-spread>
          <p className="font-semibold">How the stop of {spread.name} at {clock(spread.at)} spread</p>
          {spread.waited.length ? (
            <ol className="flex list-inside list-decimal flex-wrap gap-x-4">
              {spread.waited.map((w) => (
                <li key={w.id}>
                  <button type="button" className="min-h-11 cursor-pointer text-left underline focus-visible:outline-2 focus-visible:outline-focus"
                    onClick={() => o.seek(Math.min(replayEnd(replay), w.at))}>
                    {w.name}: {w.kind} {after(w.afterSeconds)}
                  </button>
                </li>
              ))}
            </ol>
          ) : <p>No machine is stored as waiting while it lasted.</p>}
          <p className="text-xs text-ink-muted">{SPREAD_RULE}</p>
        </div>
      )}
    </Card>
  );
}
