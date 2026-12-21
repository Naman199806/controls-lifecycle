"use client";
/**
 * Two-tap capture (brief 256). The + button opens this sheet: tap a kind (Stop, Fault, Idea, Note, Photo), tap Save.
 * Line, machine, shift and time are already filled in. Words can be spoken (browser recognition, text only) and fixed
 * before saving. With no signal the capture waits on the device and the badge says so. Afterwards a toast says where
 * it went, with Undo and "Add detail". It files a ticket (brief 195); it never writes to a plant system.
 */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button, cx } from "@/components/ui/primitives";
import { Dialog } from "@/components/ui/dialog";
import { useOnline } from "@/features/offline";
import { toAttachment } from "@/features/tickets/attachments";
import { ME, usePlaces, useTickets } from "@/features/tickets/store";
import { UNDO_MS } from "@/features/undo/logic";
import { listen, canRecognize, type Listening } from "@/features/voice/speech";
import { localeOf, pickLanguage } from "@/features/voice/logic";
import { routeContext } from "@/components/shell/context";
import { FloorMode } from "@/features/floor-mode/floor-mode";
import { useT } from "@/lib/i18n/use-locale";
import { closeCapture, dequeue, dropToast, enqueue, openCapture, pushToast, readQueue, useQueue, useSheet, useToasts, type CaptureToast } from "./capture-state";
import {
  CAPTURE_KINDS, captureProblem, kindName, shiftLabel, prefill, queueBadge, readLastLine, toTicket, wentTo, writeLastLine,
  type CaptureDraft, type CaptureKind, type Place,
} from "./quick";
import { voiceHref } from "@/features/voice/voice-fab";
import type { Attachment } from "@/features/tickets/types";

const FIELD = "min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-9 md:text-sm";
const uid = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;

/** Mounted once by the shell (inside the voice button). Renders the sheet, the toasts and the "sending" badge. */
export function CaptureHost({ pathname, lineId }: { pathname: string; lineId: string | null }) {
  const { t } = useT();
  const sheet = useSheet();
  const toasts = useToasts();
  const queue = useQueue();
  return (
    <>
      {sheet.open && <CaptureSheet key={sheet.kind ?? "pick"} initialKind={sheet.kind} pathname={pathname} lineId={lineId} />}
      {queue.length > 0 && <Flusher count={queue.length} />}
      <div data-shell-chrome data-capture-host className="pointer-events-none fixed inset-x-0 bottom-36 z-50 flex flex-col items-end gap-2 px-4 md:bottom-6 md:right-24 md:items-end md:px-0 md:left-auto" aria-live="polite">
        {queue.length > 0 && (
          <span data-testid="capture-badge" role="status" className="pointer-events-auto rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium text-ink shadow-pop">
            {queueBadge(queue.length, t)}
          </span>
        )}
        {toasts.map((x) => <ToastView key={x.id} toast={x} />)}
      </div>
    </>
  );
}

function CaptureSheet({ initialKind, pathname, lineId }: { initialKind: CaptureKind | null; pathname: string; lineId: string | null }) {
  const { t, locale } = useT();
  const places = usePlaces();
  const { create } = useTickets();
  const online = useOnline();
  const [kind, setKind] = useState<CaptureKind | null>(initialKind);
  const [text, setText] = useState("");
  const [line, setLine] = useState<string | null>(null);
  const [machine, setMachine] = useState<string | null>(null);
  const [photo, setPhoto] = useState<Attachment | null>(null);
  const [problem, setProblem] = useState("");
  const [saving, setSaving] = useState(false);
  const [heard, setHeard] = useState<"off" | "on" | "unsupported">(canRecognize() ? "off" : "unsupported");
  const listening = useRef<Listening | null>(null);
  const [now] = useState(() => new Date());
  const list: Place[] = useMemo(() => places.data ?? [], [places.data]);
  const ctx = routeContext(pathname);
  const pre = prefill({
    contextLineId: ctx?.kind === "line" ? ctx.id : null, contextMachineId: ctx?.kind === "machine" ? ctx.id : null,
    lastLineId: readLastLine() ?? lineId, places: list, now,
  });
  const lineId_ = line ?? pre.lineId;
  const machineId = machine !== null ? machine : (pre.machineId && list.find((p) => p.machine_id === pre.machineId)?.line_id === lineId_ ? pre.machineId : "");
  const lines = useMemo(() => [...new Map(list.map((p) => [p.line_id, p.line])).entries()], [list]);
  const machines = list.filter((p) => p.line_id === lineId_);
  const place = list.find((p) => p.machine_id === machineId) ?? null;
  const lineName = lines.find(([id]) => id === lineId_)?.[1];

  useEffect(() => () => listening.current?.abort(), []);

  const toggleVoice = () => {
    if (heard === "on") { listening.current?.stop(); return; }
    const l = listen(locale === "es" ? "es-US" : localeOf(pickLanguage(typeof navigator !== "undefined" ? navigator.languages : undefined)), {
      onPartial: (said) => setText(said),
      onFinal: (said) => { if (said) setText(said); setHeard("off"); listening.current = null; },
      onError: () => { setHeard("off"); listening.current = null; setProblem(t("capture.voice_failed")); },
    });
    if (l) { listening.current = l; setHeard("on"); }
  };

  const pickPhoto = async (f: File | undefined) => {
    if (!f) return;
    const r = await toAttachment(f, ME, new Date().toISOString());
    if (r.error) setProblem(r.error); else { setProblem(""); setPhoto(r.attachment ?? null); }
  };

  const save = async () => {
    if (!kind || saving) return;
    const draft: CaptureDraft = { kind, text, place, line: lineId_ && lineName ? { id: lineId_, name: lineName } : null, shift: pre.shift, at: now, photo };
    const bad = captureProblem(draft, t);
    if (bad) { setProblem(bad); return; }
    setSaving(true);
    if (lineId_) writeLastLine(lineId_);
    const ticket = toTicket(draft, ME);
    const wait = () => { const id = uid(); enqueue({ id, at: new Date().toISOString(), ticket: { ...ticket, owner: null } }); pushToast({ message: wentTo(draft, true, t), ticketId: null, ticketNumber: null, queuedId: id }); };
    try {
      if (!online) wait();
      else {
        const made = await create(ticket);
        pushToast({ message: wentTo(draft, false, t), ticketId: made.id, ticketNumber: made.number, queuedId: null });
      }
    } catch { wait(); }
    setSaving(false);
    closeCapture();
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o) { listening.current?.abort(); closeCapture(); } }} sheet
      title={t("capture.sheet_title")} description={kind ? undefined : t("capture.sheet_desc")}
      className="md:left-auto md:right-6 md:bottom-6 md:top-auto md:w-96 md:rounded-xl md:inset-x-auto">
      <FloorMode>
      {!kind ? (
        <>
        <ul className="grid grid-cols-2 gap-2" aria-label={t("capture.what_aria")}>
          {CAPTURE_KINDS.map((k) => (
            <li key={k} className={k === "photo" ? "col-span-2" : ""}>
              <button type="button" onClick={() => setKind(k)} data-capture-kind={k}
                className="flex min-h-16 w-full flex-col items-start justify-center rounded-lg border border-line bg-surface px-4 py-2 text-left hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                <span className="text-base font-semibold text-ink">{kindName(k, t)}</span>
                <span className="text-xs text-ink-muted">{t(`capture.hint_${k}`)}</span>
              </button>
            </li>
          ))}
        </ul>
        <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <Link href={voiceHref(lineId_ || lineId)} onClick={closeCapture} className="font-medium text-accent-strong underline-offset-2 hover:underline">{t("capture.voice_mode")}</Link>
          <Link href="/tickets/new" onClick={closeCapture} className="font-medium text-accent-strong underline-offset-2 hover:underline">{t("capture.full_form")}</Link>
        </p>
        </>
      ) : (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <p className="text-sm text-ink-muted" data-testid="capture-prefill"><strong className="font-semibold text-ink">{kindName(kind, t)}</strong> · {[lineName, place?.machine, shiftLabel(pre.shift, t), pre.time].filter(Boolean).join(" · ")}</p>
          <div className="grid grid-cols-2 gap-2">
            <label className="space-y-1 text-xs font-medium text-ink-muted">{t("capture.line")}
              <select aria-label={t("capture.line")} className={FIELD} value={lineId_} onChange={(e) => { setLine(e.target.value); setMachine(""); }}>
                {lines.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label>
            <label className="space-y-1 text-xs font-medium text-ink-muted">{t("capture.machine")}
              <select aria-label={t("capture.machine")} className={FIELD} value={machineId} onChange={(e) => setMachine(e.target.value)}>
                <option value="">{t("capture.whole_line")}</option>
                {machines.map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine}</option>)}
              </select>
            </label>
          </div>
          <label className="block space-y-1 text-xs font-medium text-ink-muted">{t(kind === "photo" ? "capture.words_opt" : "capture.happened_opt")}
            <textarea aria-label={t("capture.happened")} rows={3} value={text} onChange={(e) => setText(e.target.value)} className={cx(FIELD, "py-2")}
              placeholder={t(heard === "on" ? "capture.listening" : "capture.type_or_speak")} />
          </label>
          <div className="flex flex-wrap gap-2">
            {heard !== "unsupported" && <Button type="button" className="min-h-11 md:min-h-0" aria-pressed={heard === "on"} onClick={toggleVoice}>{t(heard === "on" ? "capture.stop_talking" : "capture.speak")}</Button>}
            <label className="inline-flex min-h-11 cursor-pointer items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-accent-soft focus-within:ring-2 focus-within:ring-accent md:min-h-0 md:py-1.5">
              {t(photo ? "capture.change_photo" : "capture.add_photo")}
              <input type="file" accept="image/*" capture="environment" className="sr-only" aria-label={t("capture.add_photo")} onChange={(e) => { void pickPhoto(e.target.files?.[0]); e.target.value = ""; }} />
            </label>
            {photo && <span className="self-center text-xs text-ink-muted">{photo.name}</span>}
          </div>
          {problem && <p role="alert" className="text-sm font-medium text-danger">{problem}</p>}
          {!online && <p className="text-xs text-ink-muted">{t("capture.no_signal")}</p>}
          <div className="flex gap-2 pt-1">
            <Button type="submit" variant="primary" disabled={saving} className="min-h-12 flex-1 md:min-h-9">{saving ? t("capture.saving") : t("capture.save_kind", { what: kindName(kind, t).toLowerCase() })}</Button>
            <Button type="button" className="min-h-12 md:min-h-9" onClick={() => setKind(null)}>{t("capture.back")}</Button>
          </div>
        </form>
      )}
      </FloorMode>
    </Dialog>
  );
}

function ToastView({ toast }: { toast: CaptureToast }) {
  const { t } = useT();
  const { act } = useTickets();
  const [failed, setFailed] = useState("");
  useEffect(() => { const timer = setTimeout(() => dropToast(toast.id), UNDO_MS); return () => clearTimeout(timer); }, [toast.id]);
  const undo = () => {
    if (toast.queuedId) { dequeue(toast.queuedId); dropToast(toast.id); return; }
    if (!toast.ticketId) return;
    const r = act([toast.ticketId], { kind: "status", to: "done", close_reason: "not_a_problem" });
    if (r.skipped.length) setFailed(r.skipped[0].message); else dropToast(toast.id);
  };
  return (
    <div role="status" data-testid="capture-toast" className="pointer-events-auto flex max-w-full flex-wrap items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink shadow-pop">
      <span>{failed ? `${toast.message}: ${failed}` : toast.message}</span>
      <Button size="sm" onClick={undo}>{t(failed ? "capture.try_again" : "capture.undo")}</Button>
      {toast.ticketId && <Link href={`/tickets/${encodeURIComponent(toast.ticketId)}`} onClick={() => dropToast(toast.id)} className="text-sm font-medium text-accent-strong underline-offset-2 hover:underline">{t("capture.add_detail")}</Link>}
      <Button size="sm" variant="ghost" aria-label={t("capture.dismiss")} onClick={() => dropToast(toast.id)}>✕</Button>
    </div>
  );
}

/** Sends what waited, oldest first, when the browser is online. One failure stops the run and keeps its place in line. */
function Flusher({ count }: { count: number }) {
  const { create } = useTickets();
  const online = useOnline();
  const busy = useRef(false);
  const createRef = useRef(create);
  useEffect(() => { createRef.current = create; });
  useEffect(() => {
    const run = async () => {
      if (busy.current || !navigator.onLine) return;
      busy.current = true;
      try {
        const items = readQueue().sort((a, b) => a.at.localeCompare(b.at));
        for (const q of items) {
          try { await createRef.current({ ...q.ticket, owner: ME, assignees: [ME] }); } catch { break; }
          dequeue(q.id);
        }
      } finally { busy.current = false; }
    };
    if (online) void run();
    const t = setInterval(() => void run(), 15000);
    return () => clearInterval(t);
  }, [online, count]);
  return null;
}

export { openCapture };
