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
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { getMachine } from "@/features/plants/api";
import { hintText, resolveDefaults } from "@/features/smart-defaults/logic";
import { useSmartDefaults } from "@/features/smart-defaults/use-smart-defaults";
import { useMe } from "@/features/tickets/store";
import { useLoad } from "@/features/plants/use-load";
import { intlTag, type Locale } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";
import { BigButton, BigLink } from "../floor/ui";
import { getLineQueue, getMachineQueue, isSampleMode, mergeStops, splitStop } from "./api";
import { agoLabel, atTimeOnDayOf, defaultSplitAt, mergeChoices, minutesLabel, newClientId, searchReasons, stopKey, timeOfDay, visibleStops, waitingText } from "./logic";
import { useReasonOutbox } from "./reason-outbox";
import { HoldButton, SwipeRow } from "../floor/glove-ui";
import type { QueuedReason, StopQueue, StopQueueItem, StopReasonChoice } from "./types";

const clock = (iso: string, locale: Locale) => new Date(iso).toLocaleTimeString(intlTag(locale), { hour: "2-digit", minute: "2-digit" });
const cacheKey = (k: string) => `racklore.floor.stops.cache.${k}`;

type Panel = { kind: "reason" | "merge" | "split"; stop: StopQueueItem } | null;

/** The queue from the server, or the copy saved on this phone when there is no signal. */
function useQueue(machineId: string | null, lineId: string | null, bump: string, area: string | undefined, ready: boolean) {
  const key = `${machineId ?? lineId ?? ""}${area ? `:${area}` : ""}`;
  const [cached, setCached] = useState<{ q: StopQueue; at: string } | null>(null);
  const load = useLoad(async () => {
    if (!ready) return new Promise<never>(() => {});
    try {
      const q = machineId ? await getMachineQueue(machineId) : await getLineQueue(lineId!, area);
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
  }, [key, bump, ready]);
  return { ...load, cached };
}

export function StopReasonsView({ machineId, lineId }: { machineId: string | null; lineId: string | null }) {
  const { t, locale } = useT();
  const outbox = useReasonOutbox();
  const [bump, setBump] = useState(0);
  const [panel, setPanel] = useState<Panel>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [given, setGiven] = useState<Set<string>>(() => new Set());   // stops answered in this visit: no flicker while the list reloads
  const areas = useLineArea(lineId);
  const scopeText = useScopeText();
  const q = useQueue(machineId, lineId, `${bump}:${outbox.lastSent}`, areas.area, areas.ready);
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
  const elsewhere = (data as { waiting_elsewhere?: number } | null)?.waiting_elsewhere ?? 0;
  const waitingCount = stops.length;
  const rejected = outbox.queue.filter((x) => x.status === "rejected");
  const reload = useCallback(() => setBump((n) => n + 1), []);
  const me = useMe();
  const sd = useSmartDefaults("stop-reason", me.id);
  /** The reason I gave last on this machine (else anywhere, else the team's usual), when it is still in the plant's list. */
  const lastReason = (machineId: string): { reason: StopReasonChoice; hint: string } | null => {
    const r = resolveDefaults({ fields: ["reason"], context: {}, entries: sd.entries, user: me.id, now: sd.now, noun: "reason", scope: { machine: machineId } }).reason;
    const reason = r && data?.reasons.find((x) => x.id === r.value);
    if (!r || !reason) return null;
    // The smart-defaults label is English; the same three cases, in the person's language.
    const hint = locale === "en" ? hintText(r) : t(r.source === "team" ? "stops.hint_team" : r.label.startsWith("your last on") ? "stops.hint_here" : "stops.hint_mine");
    return { reason, hint };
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
    setNotice(t("stops.saved_one", { reason: reason.label, machine: stop.machine_name }));
  }

  return (
    <div className="space-y-4" data-testid="stop-reasons">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-ink">{t("stops.title")}</h1>
          <p className="text-base text-ink-muted">{name.data ?? t(lineId ? "stops.this_line" : "stops.this_machine")}{isSampleMode() && <span className="ml-2 rounded border border-info px-1.5 py-0.5 text-xs font-semibold text-info">{t("stops.sample")}</span>}</p>
        </div>
        <BigLink href="/floor">{t("stops.floor_home")}</BigLink>
      </div>

      {lineId && <AreaFilter state={areas} className="mb-0" />}
      {areas.scope && data && (
        <p className="text-base font-semibold text-ink" data-testid="queue-scope">
          {scopeText(areas.scope)}: {t(waitingCount === 1 ? "area.queue_count_one" : "area.queue_count_other", { n: waitingCount })}
          {elsewhere > 0 && <span className="ml-2 font-normal text-ink-muted">{t(elsewhere === 1 ? "area.queue_elsewhere_one" : "area.queue_elsewhere_other", { n: elsewhere })}</span>}
        </p>
      )}

      <div role="status" aria-live="polite" data-testid="reason-sync"
        className={cx("flex min-h-12 flex-wrap items-center justify-between gap-2 rounded-lg border-2 px-3 py-1.5 text-base font-semibold",
          !online || outbox.waiting.length ? "border-accent bg-accent-soft text-ink" : "border-success bg-success-soft text-ink")}>
        <span>{!online ? (outbox.waiting.length ? t("stops.offline_waiting", { waiting: waitingText(outbox.waiting.length, t) }) : t("stops.offline_idle"))
          : outbox.waiting.length ? waitingText(outbox.waiting.length, t) : t("stops.all_sent")}</span>
        {outbox.waiting.length > 0 && online && <button type="button" onClick={() => void outbox.flush()} className="min-h-14 rounded-md border-2 border-ink/70 bg-surface px-3 text-sm">{t("stops.send_now")}</button>}
      </div>
      {q.cached && <p className="rounded-lg border-2 border-ink/40 px-3 py-2 text-base text-ink-muted" data-testid="stops-cached">{t("stops.cached", { time: clock(q.cached.at, locale) })}</p>}
      {notice && <p role="status" className="rounded-lg border-2 border-success bg-success-soft px-3 py-2 text-base font-semibold text-ink" data-testid="reason-saved">{notice}</p>}
      {rejected.length > 0 && (
        <ul className="space-y-2" aria-label={t("stops.not_accepted")}>
          {rejected.map((x) => (
            <li key={x.client_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-danger bg-danger-soft px-3 py-2 text-base text-ink">
              <span>{x.reason_label}: {x.error}</span>
              <HoldButton data-testid="remove-hold" onConfirm={() => { outbox.discard(x.client_id); setGiven((g) => { const n = new Set(g); n.delete(stopKey(x)); return n; }); reload(); }}>{t("stops.remove")}</HoldButton>
            </li>
          ))}
        </ul>
      )}

      {q.error != null && !data ? <ErrorNotice error={q.error} />
        : !data ? <div className="space-y-3" aria-label={t("stops.loading")}><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
        : stops.length === 0 ? (
          <p className="rounded-lg border-2 border-success bg-surface px-4 py-6 text-center text-lg font-semibold text-ink" data-testid="stops-empty">{t("stops.empty")}</p>
        ) : (
          <ul className="space-y-3" aria-label={t("stops.list")}>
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
  const { t, locale } = useT();
  const sug = stop.suggestion;
  const sugReason = sug ? data.reasons.find((r) => r.id === sug.reason_id) : undefined;
  const near = mergeChoices(stops, stop, data.threshold_minutes);
  return (
    <li data-testid="stop-card" className={cx("rounded-lg border-2 bg-surface", stop.ask_now ? "border-accent" : "border-ink/50")}>
      <div className="space-y-2 px-4 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-xl font-bold text-ink">{stop.machine_name} · {minutesLabel(stop.minutes, t)}</p>
          <p className="text-base text-ink-muted">{stop.ended_at ? `${clock(stop.started_at, locale)}–${clock(stop.ended_at, locale)}` : t("stops.to_now", { start: clock(stop.started_at, locale) })} · {agoLabel(stop.started_at, new Date(), t)}</p>
        </div>
        <p className="flex flex-wrap gap-2 text-sm">
          {stop.ask_now && <span className="rounded border-2 border-accent px-2 py-0.5 font-semibold text-ink">{t("stops.needs_now", { n: data.threshold_minutes })}</span>}
          {stop.fault_code && <span className="rounded border-2 border-ink/40 px-2 py-0.5 font-mono text-ink">{t("stops.fault", { code: stop.fault_code })}</span>}
          {stop.split && <span className="rounded border-2 border-ink/40 px-2 py-0.5 text-ink">{t("stops.part_of", { n: stop.segment + 1 })}</span>}
          {stop.running && <span className="rounded border-2 border-ink/40 px-2 py-0.5 text-ink">{t("stops.still_stopped")}</span>}
          {stop.not_read_after && <span className="rounded border-2 border-ink/40 px-2 py-0.5 text-ink">{t("stops.not_read_after")}</span>}
        </p>
        {sug && sugReason && (
          <div className="rounded-lg border-2 border-info bg-info-soft px-3 py-2" data-testid="suggestion">
            <p className="text-base font-semibold text-ink">{sug.text}</p>
            <p className="text-sm text-ink-muted">{t("stops.tap_confirm", { basis: sug.basis })}</p>
            <SwipeRow hint={t("stops.swipe_confirm")} onSwipe={(d) => { if (d === "right") void onGive(stop, sugReason, { note: "", photo: null, confirmed: true }); }}>
              <BigButton tone="primary" className="mt-2 w-full" onClick={() => void onGive(stop, sugReason, { note: "", photo: null, confirmed: true })}>{t("stops.confirm", { reason: sugReason.label })}</BigButton>
            </SwipeRow>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <BigButton tone={sug ? "secondary" : "primary"} aria-expanded={open === "reason"} onClick={() => onOpen(open === "reason" ? null : "reason")} className="min-w-40 flex-1">{t("stops.give")}</BigButton>
          {near.length > 0 && <BigButton aria-expanded={open === "merge"} onClick={() => onOpen(open === "merge" ? null : "merge")} className="flex-1">{t("stops.same_as", { n: near.length })}</BigButton>}
          {!stop.running && !stop.split && (stop.minutes ?? 0) >= 2 && <BigButton aria-expanded={open === "split"} onClick={() => onOpen(open === "split" ? null : "split")} className="flex-1">{t("stops.split")}</BigButton>}
        </div>
      </div>
      {open === "reason" && <ReasonPicker data={data} last={last} onPick={(r, x) => onGive(stop, r, x)} />}
      {open === "merge" && <MergePanel stop={stop} others={near} data={data} onDone={(n) => { onOpen(null); onNotice(n); onChanged(); }} />}
      {open === "split" && <SplitPanel stop={stop} onDone={() => { onOpen(null); onNotice(t("stops.split_done")); onChanged(); }} />}
    </li>
  );
}

/** Two taps: this panel opens on the first, a tile is the second. Note and photo are optional and come before the tap. */
function ReasonPicker({ data, onPick, last }: { last?: { reason: StopReasonChoice; hint: string } | null; data: StopQueue; onPick: (r: StopReasonChoice, x: { note: string; photo: Blob | null; confirmed: boolean }) => Promise<void> }) {
  const { t } = useT();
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
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { setPhotoError(t("stops.photo_type")); return; }
    if (f.size > 10 * 1024 * 1024) { setPhotoError(t("stops.photo_size")); return; }
    setPhotoError(null); setPhoto(f);
  }
  return (
    <div className="space-y-3 border-t-2 border-ink/30 px-4 py-3" data-testid="reason-picker">
      {data.sample_tree && <p className="text-sm text-ink-muted">{t("stops.sample_tree")}</p>}
      {last && (
        <div data-testid="reason-last">
          <BigButton tone="primary" className="w-full" onClick={() => tap(last.reason)}>{t("stops.same_last", { reason: last.reason.label })}</BigButton>
          <p className="mt-1 text-sm text-ink-muted">{last.hint}</p>
        </div>
      )}
      <div role="group" aria-label={t("stops.most_used")} className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {data.tiles.map((r) => (
          <button key={r.id} type="button" onClick={() => tap(r)} data-testid="reason-tile" title={r.path}
            className="flex min-h-20 items-center justify-center rounded-lg border-2 border-ink/70 bg-surface px-2 py-2 text-center text-lg font-bold text-ink hover:bg-surface-sunken focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent">{r.label}</button>
        ))}
      </div>
      <label className="block">
        <span className="block text-base font-semibold text-ink">{t("stops.search_all")}</span>
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("stops.search_hint")}
          className="mt-1 min-h-12 w-full rounded-lg border-2 border-ink/50 bg-surface px-3 text-base text-ink" />
      </label>
      {search.trim() !== "" && (found.length === 0 ? <p className="text-base text-ink-muted">{t("stops.no_match")}</p> : (
        <ul className="divide-y divide-line rounded-lg border-2 border-ink/50" aria-label={t("stops.results")}>
          {found.map((r) => (
            <li key={r.id}><button type="button" onClick={() => tap(r)} data-testid="reason-result" className="flex min-h-12 w-full flex-col items-start px-3 py-2 text-left hover:bg-surface-sunken">
              <span className="text-base font-semibold text-ink">{r.label}</span><span className="text-sm text-ink-muted">{r.path}</span></button></li>
          ))}
        </ul>
      ))}
      <div>
        <button type="button" aria-expanded={more} onClick={() => setMore((v) => !v)} className="min-h-12 text-base font-semibold text-ink underline">{t(more ? "stops.hide_extra" : "stops.add_extra")}</button>
        {more && (
          <div className="mt-2 space-y-2">
            <label className="block"><span className="block text-base font-semibold text-ink">{t("stops.note")}</span>
              <textarea value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} rows={2} className="mt-1 w-full rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-base text-ink" /></label>
            <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" capture="environment" className="sr-only" aria-label={t("stops.pick_photo")} onChange={(e) => pickPhoto(e.target.files?.[0])} />
            {photo ? <p className="text-base text-ink">{t("stops.photo_ready", { name: photo.name })} <button type="button" className="ml-2 min-h-10 font-semibold underline" onClick={() => { setPhoto(null); if (file.current) file.current.value = ""; }}>{t("stops.remove")}</button></p>
              : <BigButton onClick={() => file.current?.click()}>{t("stops.take_photo")}</BigButton>}
            {photoError && <p role="alert" className="text-base font-semibold text-danger">{photoError}</p>}
            <p className="text-sm text-ink-muted">{t("stops.extra_goes")}</p>
          </div>
        )}
      </div>
    </div>
  );
}

function MergePanel({ stop, others, data, onDone }: { stop: StopQueueItem; others: StopQueueItem[]; data: StopQueue; onDone: (n: string) => void }) {
  const { t, locale } = useT();
  const [picked, setPicked] = useState<Set<string>>(() => new Set(others.map((o) => o.stop_id)));
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [clientId] = useState(newClientId);
  async function go(r: StopReasonChoice) {
    setBusy(true); setError(null);
    try {
      const ids = [stop.stop_id, ...others.filter((o) => picked.has(o.stop_id)).map((o) => o.stop_id)];
      await mergeStops({ client_id: clientId, stop_ids: ids, reason_id: r.id });
      onDone(t("stops.saved_many", { reason: r.label, count: ids.length }));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-3 border-t-2 border-ink/30 px-4 py-3" data-testid="merge-panel">
      <p className="text-base font-semibold text-ink">{t("stops.merge_intro")}</p>
      <ul className="space-y-1">
        {others.map((o) => (
          <li key={o.stop_id}><label className="flex min-h-12 items-center gap-3 text-base text-ink">
            <input type="checkbox" className="size-6" checked={picked.has(o.stop_id)} onChange={(e) => setPicked((p) => { const n = new Set(p); if (e.target.checked) n.add(o.stop_id); else n.delete(o.stop_id); return n; })} />
            {clock(o.started_at, locale)} · {minutesLabel(o.minutes, t)}</label></li>
        ))}
      </ul>
      <div role="group" aria-label={t("stops.merge_all")} className="grid grid-cols-2 gap-3 sm:grid-cols-3">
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
  const { t, locale } = useT();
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
      <p className="text-base text-ink">{t("stops.split_intro", { from: clock(stop.started_at, locale), to: stop.ended_at ? clock(stop.ended_at, locale) : "" })}</p>
      <label className="block"><span className="block text-base font-semibold text-ink">{t("stops.split_at")}</span>
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} className="mt-1 min-h-12 rounded-lg border-2 border-ink/50 bg-surface px-3 text-lg text-ink" /></label>
      <BigButton tone="primary" disabled={!at || busy} onClick={() => void go()} className="w-full">{t("stops.split_here")}</BigButton>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

/** The floor home needs only the number waiting. */
export function ReasonsWaitingBadge() {
  const { waiting } = useReasonOutbox();
  const { t } = useT();
  if (!waiting.length) return null;
  return <p role="status" data-testid="reasons-badge" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{waitingText(waiting.length, t)}</p>;
}

