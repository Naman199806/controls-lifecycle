"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  createContext, Suspense, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode,
} from "react";
import { API_CONFIGURED } from "@/lib/api";
import { DEMO_LINE } from "../demo";
import { DEMO_PROFILE_KEY, clearDemoState, demoHomeProfile } from "./demo-state";
import { SamplePlantBadge } from "./sample-badge";
import { readSeen, tourModeRequested, writeSeen, type TourMode } from "./seen";
import type { TourRunning } from "./tour-running";

interface TourApi {
  /** Start the first-day tour (default) or the ten-minute sales demo (brief 286). */
  start: (mode?: TourMode) => void;
  running: boolean;
  /** The visitor finished or exited the tour before (localStorage). */
  seen: boolean;
}

const TourContext = createContext<TourApi>({ start: () => {}, running: false, seen: true });
export const useTour = () => useContext(TourContext);

/* ---------- "seen" flag as an external store (localStorage, guarded) ---------- */
const SEEN_EVENT = "racklore:tour-seen";
const storage = () => { try { return window.localStorage; } catch { return undefined; } };
const subscribeSeen = (cb: () => void) => {
  window.addEventListener(SEEN_EVENT, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(SEEN_EVENT, cb); window.removeEventListener("storage", cb); };
};
function markSeen() {
  writeSeen(storage());
  window.dispatchEvent(new Event(SEEN_EVENT));
}

/** Offline demo only: wipe the demo's browser state and reload Home, or the sales demo's first stop, as on a first visit. */
export function resetDemo(mode: TourMode = "first-day"): void {
  if (API_CONFIGURED) return;
  let session: Storage | undefined;
  try { session = window.sessionStorage; } catch { session = undefined; }
  clearDemoState([storage(), session]);
  // A full reload on purpose: the offline mocks keep state in memory too, and only a reload resets them.
   
  window.location.assign(mode === "demo" ? "/?tour=demo" : "/");
}

/**
 * The tour starts on Home showing the demo line's cockpit. In the offline demo, make the demo user the engineer who
 * owns that line (their Home is the cockpit) and reload with `?tour=1` so the persona is read again. Returns true when
 * a reload was started. With a real API, Home is whatever the signed-in person's Home is.
 */
function ensureDemoHome(): boolean {   // first-day tour only: the sales demo walks fixed pages
  if (API_CONFIGURED) return false;
  const st = storage();
  if (!st) return false;
  try {
    const next = demoHomeProfile(st.getItem(DEMO_PROFILE_KEY), DEMO_LINE.id);
    if (next == null) return false;
    st.setItem(DEMO_PROFILE_KEY, next);
    if (st.getItem(DEMO_PROFILE_KEY) !== next) return false;      // storage refused: start here instead of looping
  } catch {
    return false;
  }
  // A full reload on purpose: the persona provider reads the stored profile once per load.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign("/?tour=1");
  return true;
}

/**
 * Guided demo tour (investor mode, "Show me Racklore"). Mounted once in app/layout.tsx around the app shell, so it survives
 * client-side navigation between the pages it walks through. Starts from `?tour=1` or `useTour().start()`.
 */
export function TourProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<TourMode>("first-day");
  const [running, setRunning] = useState(false);
  const seen = useSyncExternalStore(subscribeSeen, () => readSeen(storage()), () => true);

  // The steps and the card load when a tour starts. If they cannot be loaded, the tour ends and the page stays as it is.
  const [Running, setCard] = useState<typeof TourRunning | null>(null);
  const end = useCallback((wasSeen: boolean) => { if (wasSeen) markSeen(); setRunning(false); }, []);
  useEffect(() => {
    if (!running || Running) return;
    let gone = false;
    import("./tour-running").then((m) => { if (!gone) setCard(() => m.TourRunning); }, () => { if (!gone) setRunning(false); });
    return () => { gone = true; };
  }, [running, Running]);
  // When the tour ends, focus goes back to what started it, if that is still on the page (brief 112:
  // focus fell to <body>). Taken at start, since the overlay remounts and moves focus on each step.
  const opener = useRef<HTMLElement | null>(null);
  const start = useCallback((m?: TourMode) => {
    const next: TourMode = m === "demo" ? "demo" : "first-day";   // a click handler may pass an event: only "demo" counts
    setMode(next);
    if (next === "first-day" && ensureDemoHome()) return;
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setRunning(true);
  }, []);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (running) { wasRunning.current = true; return; }
    if (!wasRunning.current) return;
    wasRunning.current = false;
    const el = opener.current;
    opener.current = null;
    // Next keeps a left route mounted but hidden, so "connected" is not enough: it must be visible.
    // No opener when the tour started from ?tour=1 (for example after the demo reload): use the heading.
    if (el && el.isConnected && el !== document.body && el.checkVisibility()) { el.focus({ preventScroll: true }); return; }
    // The tour moved to other pages: land on this page's heading instead of <body>.
    const heading = document.querySelector<HTMLElement>("main h1") ?? document.querySelector<HTMLElement>("main");
    if (!heading) return;
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }, [running]);
  const api = useMemo(() => ({ start, running, seen }), [start, running, seen]);

  return (
    <TourContext.Provider value={api}>
      {children}
      <Suspense fallback={null}><StartFromQuery onStart={start} /></Suspense>
      {!API_CONFIGURED && <SamplePlantBadge />}
      {running && Running && (
        <Suspense fallback={null}><Running key={mode} mode={mode} onEnd={end} onReset={() => resetDemo(mode)} /></Suspense>
      )}
    </TourContext.Provider>
  );
}

/** `?tour=1` starts the tour, then leaves the address bar (Home shows the person's own Home, not the dashboard). */
function StartFromQuery({ onStart }: { onStart: (mode: TourMode) => void }) {
  const params = useSearchParams();
  const search = params.toString();
  const pathname = usePathname();
  const router = useRouter();
  const handled = useRef<string | null>(null);
  useEffect(() => {
    if (handled.current === search) return;
    handled.current = search;
    const asked = tourModeRequested(search);
    if (!asked) return;
    onStart(asked);
    const rest = new URLSearchParams(search);
    rest.delete("tour");
    const q = rest.toString();
    router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
  }, [search, onStart, pathname, router]);
  return null;
}
