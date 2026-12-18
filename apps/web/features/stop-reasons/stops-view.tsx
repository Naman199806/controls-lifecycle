"use client";
/**
 * Stop reasons at the machine (brief 211), on the floor phone or tablet: the stops with no reason, newest first, big
 * buttons. Two taps give a reason: the stop, then a tile of the plant's loss tree (top six first, then search). A
 * suggestion from the fixed rules is shown with its basis and needs a tap to confirm. Reasons given with no signal wait
 * in the outbox. Split cuts one stop at a time into two causes; Same cause gives nearby short stops one reason.
 * Nothing here picks a reason and nothing is written to a PLC, MES or CMMS.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { cx } from "@/components/ui/primitives";
import { getMachine } from "@/features/plants/api";
import { hintText, resolveDefaults } from "@/features/smart-defaults/logic";
import { useSmartDefaults } from "@/features/smart-defaults/use-smart-defaults";
import { useMe } from "@/features/tickets/store";
import { useLoad } from "@/features/plants/use-load";
import { BigButton, BigLink } from "../floor/ui";
import { getLineQueue, getMachineQueue, isSampleMode, mergeStops, splitStop } from "./api";
import { agoLabel, atTimeOnDayOf, defaultSplitAt, mergeChoices, minutesLabel, newClientId, searchReasons, stopKey, timeOfDay, visibleStops, waitingText } from "./logic";
import { useReasonOutbox } from "./reason-outbox";
import { HoldButton, SwipeRow } from "../floor/glove-ui";
import type { QueuedReason, StopQueue, StopQueueItem, StopReasonChoice } from "./types";

const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const cacheKey = (k: string) => `racklore.floor.stops.cache.${k}`;

type Panel = { kind: "reason" | "merge" | "split"; stop: StopQueueItem } | null;

/** The queue from the server, or the copy saved on this phone when there is no signal. */
function useQueue(machineId: string | null, lineId: string | null, bump: string) {
  const key = machineId ?? lineId ?? "";
  const [cached, setCached] = useState<{ q: StopQueue; at: string } | null>(null);
  const load = useLoad(async () => {
    try {
      const q = machineId ? await getMachineQueue(machineId) : await getLineQueue(lineId!);
      try { window.localStorage.setItem(cacheKey(key), JSON.stringify({ q, at: new Date().toISOString() })); } catch { /* full */ }
      setCached(null);
      return q;
    } catch (e) {
      try {
        const raw = window.localStorage.getItem(cacheKey(key));
        if (raw) { setCached(JSON.parse(raw)); return (JSON.parse(raw) as { q: StopQueue }).q; }
      } catch { /* none saved */ }
      throw e;
    }
  }, [key, bump]);
  return { ...load, cached };
}

export function StopReasonsView({ machineId, lineId }: { machineId: string | null; lineId: string | null }) {
  const outbox = useReasonOutbox();
  const [bump, setBump] = useState(0);
  const [panel, setPanel] = useState<Panel>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [given, setGiven] = useState<Set<string>>(() => new Set());   // stops answered in this visit: no flicker while the list reloads
  const q = useQueue(machineId, lineId, `${bump}:${outbox.lastSent}`);
  const name = useLoad(async () => (machineId ? (await getMachine(machineId)).name : null), [machineId]);
  const [online, setOnline] = useState(true);
  useEffect(() => {
    // The connection is only known in the browser.
    /* eslint-disable react-hooks/set-state-in-effect */
    setOnline(navigator.onLine);
    /* eslint-enable react-hooks/set-state-in-effect */
    const up = () => setOnline(true), down = () => setOnline(false);
    window.addEventListener("online", up); window.addEventListener("offline", down);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); };
  }, []);

  const data = q.data;
  const stops = useMemo(() => (data ? visibleStops(data.stops, outbox.queue).filter((s) => !given.has(stopKey(s))) : []), [data, outbox.queue, given]);
  const rejected = outbox.queue.filter((x) => x.status === "rejected");
  const reload = useCallback(() => setBump((n) => n + 1), []);
  const me = useMe();
  const sd = useSmartDefaults("stop-reason", me.id);
  /** The reason I gave last on this machine (else anywhere, else the team's usual), when it is still in the plant's list. */
  const lastReason = (machineId: string): { reason: StopReasonChoice; hint: string } | null => {
    const r = resolveDefaults({ fields: ["reason"], context: {}, entries: sd.entries, user: me.id, now: sd.now, noun: "reason", scope: { machine: machineId } }).reason;
    const reason = r && data?.reasons.find((x) => x.id === r.value);
    return r && reason ? { reason, hint: hintText(r) } : null;
  };

  async function give(stop: StopQueueItem, reason: StopReasonChoice, extra: { note: string; photo: Blob | null; confirmed: boolean }) {
    const photoId = extra.photo ? newClientId() : null;
    const item: QueuedReason = {
      client_id: newClientId(), stop_id: stop.stop_id, segment: stop.segment as 0 | 1, reason_id: reason.id, reason_label: reason.label,
      note: extra.note.trim() || null, photo_id: photoId, photo_ref: null, confirmed_suggestion: extra.confirmed, at: new Date().toISOString(), status: "waiting",
    };
    setPanel(null);
    setGiven((g) => new Set(g).add(stopKey(stop)));
    sd.remember({ reason: reason.id, machine: stop.machine_id });
    await outbox.add(item, extra.photo);
    setNotice(`${reason.label} saved for ${stop.machine_name}.`);
  }

  return (
    <div className="space-y-4" data-testid="stop-reasons">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-ink">Stops that need a reason</h1>
          <p className="text-base text-ink-muted">{name.data ?? (lineId ? "This line" : "This machine")}{isSampleMode() && <span className="ml-2 rounded border border-info px-1.5 py-0.5 text-xs font-semibold text-info">Sample data</span>}</p>
        </div>
        <BigLink href="/floor">Floor home</BigLink>
      </div>

      <div role="status" aria-live="polite" data-testid="reason-sync"
        className={cx("flex min-h-12 flex-wrap items-center justify-between gap-2 rounded-lg border-2 px-3 py-1.5 text-base font-semibold",
          !online || outbox.waiting.length ? "border-accent bg-accent-soft text-ink" : "border-success bg-success-soft text-ink")}>
        <span>{!online ? (outbox.waiting.length ? `No signal. ${waitingText(outbox.waiting.length)}` : "No signal. Reasons you give are saved on this phone.")
          : outbox.waiting.length ? waitingText(outbox.waiting.length) : "All reasons sent."}</span>
        {outbox.waiting.length > 0 && online && <button type="button" onClick={() => void outbox.flush()} className="min-h-14 rounded-md border-2 border-ink/70 bg-surface px-3 text-sm">Send now</button>}
      </div>
      {q.cached && <p className="rounded-lg border-2 border-ink/40 px-3 py-2 text-base text-ink-muted" data-testid="stops-cached">Saved on this phone at {clock(q.cached.at)}. Newer stops show once you have signal.</p>}
      {notice && <p role="status" className="rounded-lg border-2 border-success bg-success-soft px-3 py-2 text-base font-semibold text-ink" data-testid="reason-saved">{notice}</p>}
      {rejected.length > 0 && (
        <ul className="space-y-2" aria-label="Not accepted">
          {rejected.map((x) => (
            <li key={x.client_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-danger bg-danger-soft px-3 py-2 text-base text-ink">
              <span>{x.reason_label}: {x.error}</span>
              <HoldButton data-testid="remove-hold" onConfirm={() => { outbox.discard(x.client_id); setGiven((g) => { const n = new Set(g); n.delete(stopKey(x)); return n; }); reload(); }}>Remove</HoldButton>
            </li>
          ))}
        </ul>
      )}

      {q.error != null && !data ? <ErrorNotice error={q.error} />
        : !data ? <div className="space-y-3" aria-label="Loading stops"><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
        : stops.length === 0 ? (
          <p className="rounded-lg border-2 border-success bg-surface px-4 py-6 text-center text-lg font-semibold text-ink" data-testid="stops-empty">Every stop has a reason. Nothing to do.</p>
        ) : (
          <ul className="space-y-3" aria-label="Stops without a reason">
            {stops.map((s) => (
              <StopCard key={`${s.stop_id}:${s.segment}`} stop={s} data={data} stops={stops} open={panel?.stop === s ? panel.kind : null}
                onOpen={(kind) => { setNotice(null); setPanel(kind ? { kind, stop: s } : null); }}
                onGive={give} onChanged={reload} onNotice={setNotice} last={lastReason(s.machine_id)} />
            ))}
          </ul>
        )}
    </div>
  );
}

function StopCard({ stop, data, stops, open, onOpen, onGive, onChanged, onNotice, last }: {
  last?: { reason: StopReasonChoice; hint: string } | null;
  stop: StopQueueItem; data: StopQueue; stops: StopQueueItem[]; open: "reason" | "merge" | "split" | null;
  onOpen: (k: "reason" | "merge" | "split" | null) => void;
  onGive: (s: StopQueueItem, r: StopReasonChoice, x: { note: string; photo: Blob | null; confirmed: boolean }) => Promise<void>;
  onChanged: () => void; onNotice: (t: string) => void;
}) {
  const sug = stop.suggestion;
  const sugReason = sug ? data.reasons.find((r) => r.id === sug.reason_id) : undefined;
  const near = mergeChoices(stops, stop, data.threshold_minutes);
  return (
    <li data-testid="stop-card" className={cx("rounded-lg border-2 bg-surface", stop.ask_now ? "border-accent" : "border-ink/50")}>
      <div className="space-y-2 px-4 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-xl font-bold text-ink">{stop.machine_name} · {minutesLabel(stop.minutes)}</p>
          <p className="text-base text-ink-muted">{clock(stop.started_at)}{stop.ended_at ? `–${clock(stop.ended_at)}` : " to now"} · {agoLabel(stop.started_at, new Date())}</p>
        </div>
        <p className="flex flex-wrap gap-2 text-sm">
          {stop.ask_now && <span className="rounded border-2 border-accent px-2 py-0.5 font-semibold text-ink">Longer than {data.threshold_minutes} min: needs a reason now</span>}
          {stop.fault_code && <span className="rounded border-2 border-ink/40 px-2 py-0.5 font-mono text-ink">Fault {stop.fault_code}</span>}
          {stop.split && <span className="rounded border-2 border-ink/40 px-2 py-0.5 text-ink">Part {stop.segment + 1} of 2</span>}
          {stop.running && <span className="rounded border-2 border-ink/40 px-2 py-0.5 text-ink">Still stopped</span>}
        </p>
        {sug && sugReason && (
          <div className="rounded-lg border-2 border-info bg-info-soft px-3 py-2" data-testid="suggestion">
            <p className="text-base font-semibold text-ink">{sug.text}</p>
            <p className="text-sm text-ink-muted">{sug.basis} Tap to confirm, or pick another reason.</p>
            <SwipeRow hint="Or swipe right to confirm." onSwipe={(d) => { if (d === "right") void onGive(stop, sugReason, { note: "", photo: null, confirmed: true }); }}>
              <BigButton tone="primary" className="mt-2 w-full" onClick={() => void onGive(stop, sugReason, { note: "", photo: null, confirmed: true })}>Confirm: {sugReason.label}</BigButton>
            </SwipeRow>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <BigButton tone={sug ? "secondary" : "primary"} aria-expanded={open === "reason"} onClick={() => onOpen(open === "reason" ? null : "reason")} className="min-w-40 flex-1">Give a reason</BigButton>
          {near.length > 0 && <BigButton aria-expanded={open === "merge"} onClick={() => onOpen(open === "merge" ? null : "merge")} className="flex-1">Same cause as {near.length} nearby</BigButton>}
          {!stop.running && !stop.split && (stop.minutes ?? 0) >= 2 && <BigButton aria-expanded={open === "split"} onClick={() => onOpen(open === "split" ? null : "split")} className="flex-1">Two causes: split</BigButton>}
        </div>
      </div>
      {open === "reason" && <ReasonPicker data={data} last={last} onPick={(r, x) => onGive(stop, r, x)} />}
      {open === "merge" && <MergePanel stop={stop} others={near} data={data} onDone={(n) => { onOpen(null); onNotice(n); onChanged(); }} />}
      {open === "split" && <SplitPanel stop={stop} onDone={() => { onOpen(null); onNotice("Split in two. Give each part its reason."); onChanged(); }} />}
    </li>
  );
}

/** Two taps: this panel opens on the first, a tile is the second. Note and photo are optional and come before the tap. */
function ReasonPicker({ data, onPick, last }: { last?: { reason: StopReasonChoice; hint: string } | null; data: StopQueue; onPick: (r: StopReasonChoice, x: { note: string; photo: Blob | null; confirmed: boolean }) => Promise<void> }) {
  const [search, setSearch] = useState("");
  const [more, setMore] = useState(false);
  const [note, setNote] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const found = searchReasons(data.reasons, search);
  const tap = (r: StopReasonChoice) => void onPick(r, { note, photo, confirmed: false });
  function pickPhoto(f: File | undefined) {
    if (!f) return;
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { setPhotoError("Use a PNG, JPEG or WebP photo."); return; }
    if (f.size > 10 * 1024 * 1024) { setPhotoError("The photo is over 10 MB."); return; }
    setPhotoError(null); setPhoto(f);
  }
  return (
    <div className="space-y-3 border-t-2 border-ink/30 px-4 py-3" data-testid="reason-picker">
      {data.sample_tree && <p className="text-sm text-ink-muted">Sample reasons. The plant&apos;s own loss tree replaces these when it is set up.</p>}
      {last && (
        <div data-testid="reason-last">
          <BigButton tone="primary" className="w-full" onClick={() => tap(last.reason)}>Same as last time: {last.reason.label}</BigButton>
          <p className="mt-1 text-sm text-ink-muted">{last.hint}</p>
        </div>
      )}
      <div role="group" aria-label="Most used reasons" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {data.tiles.map((r) => (
          <button key={r.id} type="button" onClick={() => tap(r)} data-testid="reason-tile" title={r.path}
            className="flex min-h-20 items-center justify-center rounded-lg border-2 border-ink/70 bg-surface px-2 py-2 text-center text-lg font-bold text-ink hover:bg-surface-sunken focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent">{r.label}</button>
        ))}
      </div>
      <label className="block">
        <span className="block text-base font-semibold text-ink">Or search all reasons</span>
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Type a word, like jam or label"
          className="mt-1 min-h-12 w-full rounded-lg border-2 border-ink/50 bg-surface px-3 text-base text-ink" />
      </label>
      {search.trim() !== "" && (found.length === 0 ? <p className="text-base text-ink-muted">No reason matches. Try another word.</p> : (
        <ul className="divide-y divide-line rounded-lg border-2 border-ink/50" aria-label="Search results">
          {found.map((r) => (
            <li key={r.id}><button type="button" onClick={() => tap(r)} data-testid="reason-result" className="flex min-h-12 w-full flex-col items-start px-3 py-2 text-left hover:bg-surface-sunken">
              <span className="text-base font-semibold text-ink">{r.label}</span><span className="text-sm text-ink-muted">{r.path}</span></button></li>
          ))}
        </ul>
      ))}
      <div>
        <button type="button" aria-expanded={more} onClick={() => setMore((v) => !v)} className="min-h-12 text-base font-semibold text-ink underline">{more ? "Hide note and photo" : "Add a note or photo (optional)"}</button>
        {more && (
          <div className="mt-2 space-y-2">
            <label className="block"><span className="block text-base font-semibold text-ink">Note</span>
              <textarea value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} rows={2} className="mt-1 w-full rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-base text-ink" /></label>
            <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" capture="environment" className="sr-only" aria-label="Pick a photo" onChange={(e) => pickPhoto(e.target.files?.[0])} />
            {photo ? <p className="text-base text-ink">Photo ready: {photo.name} <button type="button" className="ml-2 min-h-10 font-semibold underline" onClick={() => { setPhoto(null); if (file.current) file.current.value = ""; }}>Remove</button></p>
              : <BigButton onClick={() => file.current?.click()}>Take a photo</BigButton>}
            {photoError && <p role="alert" className="text-base font-semibold text-danger">{photoError}</p>}
            <p className="text-sm text-ink-muted">The note and photo go with the reason you tap next.</p>
          </div>
        )}
      </div>
    </div>
  );
}

function MergePanel({ stop, others, data, onDone }: { stop: StopQueueItem; others: StopQueueItem[]; data: StopQueue; onDone: (n: string) => void }) {
  const [picked, setPicked] = useState<Set<string>>(() => new Set(others.map((o) => o.stop_id)));
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [clientId] = useState(newClientId);
  async function go(r: StopReasonChoice) {
    setBusy(true); setError(null);
    try {
      const ids = [stop.stop_id, ...others.filter((o) => picked.has(o.stop_id)).map((o) => o.stop_id)];
      await mergeStops({ client_id: clientId, stop_ids: ids, reason_id: r.id });
      onDone(`${r.label} saved for ${ids.length} stops.`);
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-3 border-t-2 border-ink/30 px-4 py-3" data-testid="merge-panel">
      <p className="text-base font-semibold text-ink">One cause for these short stops. Untick any that were something else.</p>
      <ul className="space-y-1">
        {others.map((o) => (
          <li key={o.stop_id}><label className="flex min-h-12 items-center gap-3 text-base text-ink">
            <input type="checkbox" className="size-6" checked={picked.has(o.stop_id)} onChange={(e) => setPicked((p) => { const n = new Set(p); if (e.target.checked) n.add(o.stop_id); else n.delete(o.stop_id); return n; })} />
            {clock(o.started_at)} · {minutesLabel(o.minutes)}</label></li>
        ))}
      </ul>
      <div role="group" aria-label="Reason for all" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {data.tiles.map((r) => (
          <button key={r.id} type="button" disabled={busy || picked.size === 0} onClick={() => void go(r)}
            className="flex min-h-16 items-center justify-center rounded-lg border-2 border-ink/70 bg-surface px-2 text-center text-lg font-bold text-ink disabled:opacity-50">{r.label}</button>
        ))}
      </div>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

function SplitPanel({ stop, onDone }: { stop: StopQueueItem; onDone: () => void }) {
  const [time, setTime] = useState(() => timeOfDay(defaultSplitAt(stop.started_at, stop.ended_at ?? stop.started_at)));
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const at = atTimeOnDayOf(stop.started_at, time);
  async function go() {
    if (!at) return;
    setBusy(true); setError(null);
    try { await splitStop(stop.stop_id, at); onDone(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-3 border-t-2 border-ink/30 px-4 py-3" data-testid="split-panel">
      <p className="text-base text-ink">The stop ran {clock(stop.started_at)}–{stop.ended_at ? clock(stop.ended_at) : ""}. Pick the time the first cause ended. The original stop stays as it was.</p>
      <label className="block"><span className="block text-base font-semibold text-ink">Split at</span>
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} className="mt-1 min-h-12 rounded-lg border-2 border-ink/50 bg-surface px-3 text-lg text-ink" /></label>
      <BigButton tone="primary" disabled={!at || busy} onClick={() => void go()} className="w-full">Split here</BigButton>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

/** The floor home needs only the number waiting. */
export function ReasonsWaitingBadge() {
  const { waiting } = useReasonOutbox();
  if (!waiting.length) return null;
  return <p role="status" data-testid="reasons-badge" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{waitingText(waiting.length)}</p>;
}

