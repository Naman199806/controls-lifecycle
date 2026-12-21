"use client";
/** The overlay switches and the shift replay bar (brief 313). Every overlay that is on states its rule and source. */
import { Button, Card, Select, cx } from "@/components/ui/primitives";
import { OVERLAYS } from "./overlays";
import { SPEEDS, STEP_MS } from "./replay";
import type { Mark } from "./types";
import type { MapOverlays, Speed } from "./use-overlays";

const LEVEL = ["border-line bg-surface text-ink-muted", "border-line-strong bg-surface text-ink", "border-status-eol bg-status-eol-soft text-ink", "border-danger bg-danger-soft text-ink font-semibold"];

/** A machine's marks as small worded chips, for a drawing or a list. */
export function MarkChips({ marks, className }: { marks: ReadonlyArray<Mark>; className?: string }) {
  return (
    <span className={cx("flex flex-col items-center gap-0.5", className)}>
      {marks.map((m) => (
        <span key={m.overlay} data-mark={m.overlay} data-level={m.level} title={m.text}
          className={cx("w-max max-w-48 rounded border px-1 text-center text-xs", LEVEL[m.level])}>{m.text}</span>
      ))}
    </span>
  );
}

export function OverlayControls({ o }: { o: MapOverlays }) {
  const shown = OVERLAYS.filter((v) => o.on.has(v.id));
  const fmt = (ms: number, opts: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-GB", { ...opts, timeZone: o.replay?.tz }).format(new Date(ms));
  const clock = (ms: number) => fmt(ms, { hour: "2-digit", minute: "2-digit" });
  return (
    <div data-overlays className="mb-3 space-y-2">
      <div role="group" aria-label="Map overlays" className="flex flex-wrap items-center gap-2">
        {OVERLAYS.map((v) => (
          <Button key={v.id} size="sm" variant={o.on.has(v.id) ? "primary" : "secondary"} aria-pressed={o.on.has(v.id)} onClick={() => o.toggle(v.id)}>{v.label}</Button>
        ))}
        <Button size="sm" onClick={o.replaying ? o.closeReplay : o.openReplay}>{o.replaying ? "Back to live" : "Replay a shift"}</Button>
      </div>
      {o.error != null && <p role="alert" className="text-sm text-danger">An overlay could not be loaded. It is tried again every minute.</p>}
      {o.replaying && (
        <Card data-replay className="px-3 py-2">
          {!o.replay ? <p role="status" className="text-sm text-ink-muted">Loading the shift…</p> : !o.shift ? (
            <p className="text-sm text-ink-muted">No shift with stored history yet.</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Select aria-label="Shift" className="!w-auto" value={o.shift.start} onChange={(e) => o.chooseShift(e.target.value)}>
                  {o.replay.shifts.map((s) => <option key={s.start} value={s.start}>{`${s.day} · shift ${s.name} · from ${clock(Date.parse(s.start))}`}</option>)}
                </Select>
                <Button size="sm" onClick={o.togglePlay}>{o.playing ? "Pause" : "Play"}</Button>
                <Select aria-label="Replay speed" className="!w-auto" value={o.speed} onChange={(e) => o.setSpeed(Number(e.target.value) as Speed)}>
                  {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
                </Select>
                <output data-replay-time className="text-sm font-semibold tabular-nums text-ink">{clock(o.t)}</output>
              </div>
              <input type="range" aria-label="Time in the shift" className="mt-2 h-11 w-full accent-accent" min={o.shiftStart} max={o.end} step={STEP_MS}
                value={o.t} aria-valuetext={clock(o.t)} onChange={(e) => o.seek(Number(e.target.value))} />
              <p className="text-xs text-ink-muted">
                Replay of stored history, {o.replay.tz} time. {o.replay.basis} Machine cards still show the machine as it is now.
                {o.replay.unassigned_stops > 0 && ` ${o.replay.unassigned_stops} stops of this shift name no machine and are not on the map.`}
              </p>
            </>
          )}
        </Card>
      )}
      {shown.length > 0 && (
        <dl data-overlay-rules className="space-y-1 text-xs text-ink-muted">
          {shown.map((v) => (
            <div key={v.id}>
              <dt className="inline font-semibold text-ink">{v.label}: </dt>
              <dd className="inline">{v.rule} Source: {v.source}.</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
