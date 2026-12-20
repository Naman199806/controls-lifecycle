"use client";
/** Phone notification for the line owner's act-now card (brief 284): opt-in, off by default, silent in quiet hours, once
 *  per stop. Preferences stay in this browser. The rules (quiet hours, once per stop) are in live/kpi-logic. */
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Field, Input } from "@/components/ui/primitives";
import { DEFAULT_PUSH, shouldPush, cardKey, validatePushPrefs, type PushPrefs } from "../live/kpi-logic";
import type { ActNow } from "../live/kpi-types";

const KEY = "act-now-push";
const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
const raw = () => localStorage.getItem(KEY) ?? "";
const parse = (r: string): PushPrefs => { try { return r ? { ...DEFAULT_PUSH, ...JSON.parse(r) } : DEFAULT_PUSH; } catch { return DEFAULT_PUSH; } };

export function usePushPrefs(): [PushPrefs, (p: PushPrefs) => void] {
  const r = useSyncExternalStore(subscribe, raw, () => "");
  const p = useMemo(() => parse(r), [r]);
  return [p, (n) => { localStorage.setItem(KEY, JSON.stringify(n)); listeners.forEach((l) => l()); }];
}

/** Shows a notification for a new act-now card when the owner opted in and it is not quiet hours. */
export function useActNowNotify(card: ActNow | null) {
  const [prefs] = usePushPrefs();
  const sent = useRef(new Set<string>());
  useEffect(() => {
    if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
    if (!shouldPush(card, prefs, new Date(), sent.current) || !card) return;
    sent.current.add(cardKey(card));
    new Notification(card.title, { body: card.why, tag: cardKey(card) });
  }, [card, prefs]);
}

export function ActNowPushSettings() {
  const [prefs, setPrefs] = usePushPrefs();
  const [msg, setMsg] = useState<string | null>(null);
  const toggle = async (on: boolean) => {
    if (on && typeof Notification !== "undefined" && Notification.permission === "default") await Notification.requestPermission();
    if (on && typeof Notification !== "undefined" && Notification.permission === "denied") { setMsg("Notifications are blocked in this browser."); return; }
    setMsg(null); setPrefs({ ...prefs, enabled: on });
  };
  const set = (k: "quiet_start" | "quiet_end") => (e: React.ChangeEvent<HTMLInputElement>) => {
    const next = { ...prefs, [k]: e.target.value || null };
    const err = validatePushPrefs(next);
    setMsg(err); if (!err) setPrefs(next);
  };
  return (
    <section aria-label="Act-now notifications" className="space-y-2 rounded-lg border border-line p-3 text-sm" data-testid="act-now-push">
      <label className="flex items-center gap-2 font-medium text-ink">
        <input type="checkbox" checked={prefs.enabled} onChange={(e) => void toggle(e.target.checked)} /> Tell me on this phone when a machine is stopped longer than usual
      </label>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Quiet from"><Input type="time" value={prefs.quiet_start ?? ""} onChange={set("quiet_start")} /></Field>
        <Field label="Quiet until"><Input type="time" value={prefs.quiet_end ?? ""} onChange={set("quiet_end")} /></Field>
      </div>
      <p className="text-xs text-ink-muted">Off by default. Nothing is sent during quiet hours, and each stop is sent once.</p>
      {msg && <p role="status" className="text-xs text-danger">{msg}</p>}
    </section>
  );
}
