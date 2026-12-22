"use client";
/** Contrast, text size, install and "Notify me" for the floor home (brief 205). Push permission is asked only on the tap. */
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n/use-locale";
import { useDisplay } from "./display-provider";
import { BigButton } from "./ui";

interface InstallEvent extends Event { prompt(): Promise<void>; userChoice: Promise<{ outcome: string }> }
const INSTALL_SEEN = "racklore.floor.install.seen.v1";
const NOTIFY_KEY = "racklore.floor.notify.v1";

/** Shown once: the browser's install prompt, then never again (dismiss or accept). */
export function InstallBanner() {
  const { t } = useT();
  const [ev, setEv] = useState<InstallEvent | null>(null);
  useEffect(() => {
    try { if (window.localStorage.getItem(INSTALL_SEEN)) return; } catch { /* show */ }
    const on = (e: Event) => { e.preventDefault(); setEv(e as InstallEvent); };
    window.addEventListener("beforeinstallprompt", on);
    return () => window.removeEventListener("beforeinstallprompt", on);
  }, []);
  if (!ev) return null;
  const done = () => { try { window.localStorage.setItem(INSTALL_SEEN, "1"); } catch { /* shown again */ } setEv(null); };
  return (
    <div role="region" aria-label={t("settings.install_region")} data-testid="install-banner" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-ink/60 bg-surface px-3 py-2">
      <span className="text-base font-semibold text-ink">{t("settings.install")}</span>
      <span className="flex gap-2">
        <BigButton tone="primary" onClick={() => { void ev.prompt().then(() => ev.userChoice).finally(done); }}>{t("settings.install_btn")}</BigButton>
        <BigButton onClick={done}>{t("settings.not_now")}</BigButton>
      </span>
    </div>
  );
}

function b64(s: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (s.length % 4)) % 4);
  const raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** "Notify me": asks permission on the tap, then subscribes when the plant has a push key (204's channel). */
export function NotifyMe() {
  const { t } = useT();
  const [state, setState] = useState<"idle" | "on" | "denied" | "unsupported">("idle");
  useEffect(() => {
    // Browser capabilities are only known after mount.
    /* eslint-disable react-hooks/set-state-in-effect */
    if (typeof Notification === "undefined" || !("serviceWorker" in navigator)) setState("unsupported");
    else if (Notification.permission === "denied") setState("denied");
    else if (Notification.permission === "granted" && window.localStorage.getItem(NOTIFY_KEY)) setState("on");
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);
  async function enable() {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") { setState(perm === "denied" ? "denied" : "idle"); return; }
    try {
      const key = process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY;
      const reg = await navigator.serviceWorker.ready;
      if (key) await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(key) });
      window.localStorage.setItem(NOTIFY_KEY, "1");
    } catch { /* stays on for local notices; the server subscription is retried on the next tap */ }
    setState("on");
  }
  if (state === "unsupported") return null;
  return (
    <BigButton data-testid="notify-me" disabled={state === "on" || state === "denied"} onClick={() => void enable()}>
      {t(state === "on" ? "settings.notify_on" : state === "denied" ? "settings.notify_blocked" : "settings.notify")}
    </BigButton>
  );
}

export function DisplayToggles() {
  const { t } = useT();
  const { d, toggleContrast, cycleSize, toggleGlove, toggleAuto } = useDisplay();
  const sensor = typeof window !== "undefined" && "AmbientLightSensor" in window;
  return (
    <div className="flex flex-wrap gap-2" aria-label={t("settings.display")}>
      <BigButton aria-pressed={d.contrast} onClick={toggleContrast} data-testid="contrast-toggle">{t(d.contrast ? "settings.contrast_on" : "settings.contrast_off")}</BigButton>
      <BigButton aria-pressed={d.glove} onClick={toggleGlove} data-testid="glove-toggle">{t(d.glove ? "settings.glove_on" : "settings.glove_off")}</BigButton>
      {sensor && <BigButton aria-pressed={d.auto} onClick={toggleAuto} data-testid="sunlight-auto-toggle">{t(d.auto ? "settings.sensor_on" : "settings.sensor_off")}</BigButton>}
      <BigButton onClick={cycleSize} data-testid="size-toggle">{t(`settings.size_${d.size}`)}</BigButton>
    </div>
  );
}
