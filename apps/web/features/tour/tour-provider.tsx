"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  createContext, Suspense, useCallback, useContext, useEffect, useId, useMemo, useReducer, useRef, useState,
  useSyncExternalStore, type ReactNode,
} from "react";
import { Button, cx } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { DEMO_LINE, SAMPLE_LABEL } from "../demo";
import { DEMO_PROFILE_KEY, clearDemoState, demoHomeProfile } from "./demo-state";
import {
  IDLE, activeSteps, keyAction, placePopover, progressLabel, readSeen, reduce, routeFound, routeMatches, stepPath, tourModeRequested,
  writeSeen, type Placement, type Rect, type TourAction, type TourMode, type TourStep,
} from "./machine";
import { DEMO_TOUR_NAME, demoStepsFor } from "./demo-steps";
import { SamplePlantBadge } from "./sample-badge";
import { useRole } from "@/features/roles";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useAuth } from "@/lib/auth/auth-provider";
import { TOUR_NAME, tourStepsFor } from "./steps";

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
  const steps = useAvailableSteps(mode);
  const [state, dispatchRaw] = useReducer(
    (s: typeof IDLE, a: TourAction) => reduce(s, a, steps.length), IDLE,
  );
  const seen = useSyncExternalStore(subscribeSeen, () => readSeen(storage()), () => true);

  const dispatch = useCallback((a: TourAction) => {
    if (a.type === "exit") markSeen();
    dispatchRaw(a);
  }, []);
  // When the tour ends, focus goes back to what started it, if that is still on the page (brief 112:
  // focus fell to <body>). Taken at start, since the overlay remounts and moves focus on each step.
  const opener = useRef<HTMLElement | null>(null);
  const start = useCallback((m?: TourMode) => {
    const next: TourMode = m === "demo" ? "demo" : "first-day";   // a click handler may pass an event: only "demo" counts
    setMode(next);
    if (next === "first-day" && ensureDemoHome()) return;
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dispatch({ type: "start" });
  }, [dispatch]);
  const running = state.status === "running";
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
  const api = useMemo(() => ({ start, running: state.status === "running", seen }), [start, state.status, seen]);

  return (
    <TourContext.Provider value={api}>
      {children}
      <Suspense fallback={null}><StartFromQuery onStart={start} /></Suspense>
      {!API_CONFIGURED && <SamplePlantBadge />}
      {state.status === "running" && (
        <Suspense fallback={null}>
          <TourOverlay mode={mode} steps={steps} index={Math.min(state.index, steps.length - 1)} device={state.device} dispatch={dispatch}
            onFinish={() => { markSeen(); dispatchRaw({ type: "next" }); }} />
        </Suspense>
      )}
    </TourContext.Provider>
  );
}

const OPTIONAL_ROUTES = [...new Set(tourStepsFor().flatMap((s) => (s.requires ? [s.requires] : [])))];

/** Core steps at once; an optional step joins when a HEAD request finds its page (e.g. proposals, brief 78). */
function useAvailableSteps(mode: TourMode): TourStep[] {
  const { role } = useRole();
  const [found, setFound] = useState<ReadonlySet<string>>(() => new Set());
  const { enabled, user } = useAuth();
  const { tenants } = useTenant();
  // Brief 384: the tour walks pages inside the app; nobody to walk, nothing to look for.
  const nobody = enabled && !(user && tenants?.length);
  useEffect(() => {
    if (!OPTIONAL_ROUTES.length || nobody) return;
    let cancelled = false;
    const probe = (path: string) => fetch(path, { method: "HEAD", cache: "no-store" })
      .then((r) => (routeFound(r.status) ? path : null), () => null);
    void Promise.all(OPTIONAL_ROUTES.map(probe)).then((hits) => {
      if (!cancelled) setFound(new Set(hits.filter((h): h is string => h != null)));
    });
    return () => { cancelled = true; };
  }, [nobody]);
  return useMemo(
    () => (mode === "demo" ? demoStepsFor() : activeSteps(tourStepsFor(role), (p) => found.has(p))), [found, role, mode]);
}

/** Read-only demo lookup: type into a React-controlled field and submit its form, as a person would. */
function fillAndSubmit(field: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(field, value);
  field.dispatchEvent(new Event("input", { bubbles: true }));
  // Let React re-render with the new value (it enables the submit button) before submitting.
  requestAnimationFrame(() => field.form?.requestSubmit());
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

const isTyping = (el: EventTarget | null) => {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return true;
  return /^(tab|slider|listbox|option|combobox|menuitem)$/.test(el.getAttribute("role") ?? "");
};

const visible = (el: Element) => {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
};

/** The first selector is what the step is about; fallbacks only count once data had time to load. */
function findTarget(step: TourStep, allowFallback: boolean): HTMLElement | null {
  for (const sel of allowFallback ? step.target : step.target.slice(0, 1)) {
    const el = Array.from(document.querySelectorAll<HTMLElement>(sel)).find(visible);
    if (el) return el;
  }
  return null;
}

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

function scrollToTarget(el: HTMLElement) {
  const r = el.getBoundingClientRect();
  const vh = window.innerHeight;
  const mobile = window.innerWidth < 768;
  // Mobile: put the target under the top bar, above the bottom sheet. Desktop: center it when it fits.
  const y = mobile ? r.top - 72 : r.height < vh - 260 ? r.top - (vh - 220 - r.height) / 2 : r.top - 24;
  window.scrollTo({ top: Math.max(0, window.scrollY + y), behavior: reducedMotion() ? "auto" : "smooth" });
}

const toRect = (r: DOMRect): Rect => ({ top: r.top, left: r.left, width: r.width, height: r.height });
const PAD = 6;
/** How long to wait for a page's data before showing the step without a highlight. */
const FIND_TIMEOUT_MS = 8000;
const FALLBACK_AFTER_MS = 2500;
/** A use-case step whose demo data never shows up is skipped after this long. */
const SKIP_AFTER_MS = 4000;

const anyVisible = (selectors: string[]) =>
  selectors.some((sel) => Array.from(document.querySelectorAll(sel)).some(visible));

const NOTES_KEY = "racklore.tour.notes";

function TourOverlay({ mode, steps, index, device, dispatch, onFinish }: {
  mode: TourMode; steps: TourStep[]; index: number; device: string | null; dispatch: (a: TourAction) => void; onFinish: () => void;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const step = steps[index];
  const total = steps.length;
  const last = index === total - 1;
  const path = stepPath(step, { devicePath: device });
  const here = routeMatches(path, { pathname, search });

  const [target, setTarget] = useState<{ step: string; el: HTMLElement | null } | null>(null);
  const [rect, setRect] = useState<Rect | null>(null);
  const [place, setPlace] = useState<Placement | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const nextBtn = useRef<HTMLButtonElement>(null);
  const demo = mode === "demo";
  // The overlay mounts only after the tour starts in the browser, so reading storage here is safe.
  const [notesOn, setNotesOn] = useState(() => { try { return window.localStorage.getItem(NOTES_KEY) === "1"; } catch { return false; } });
  const toggleNotes = useCallback(() => {
    setNotesOn((on) => {
      try { window.localStorage.setItem(NOTES_KEY, on ? "0" : "1"); } catch { /* not remembered */ }
      return !on;
    });
  }, []);
  const titleId = useId();
  const bodyId = useId();

  // 1. Go to the step's page.
  useEffect(() => {
    if (!here) router.push(path, { scroll: false });
  }, [here, path, router]);

  // 2. Wait for the target, scroll it into view, remember the top-risk device.
  useEffect(() => {
    if (!here) return;
    let cancelled = false;
    const started = Date.now();
    let filled = !step.fill;
    const look = () => {
      if (cancelled) return;
      if (!filled && step.fill) {
        const field = Array.from(document.querySelectorAll<HTMLInputElement>(step.fill.field)).find(visible);
        if (field) { fillAndSubmit(field, step.fill.value); filled = true; }
        else if (Date.now() - started < FIND_TIMEOUT_MS) { timer = window.setTimeout(look, 120); return; }
      }
      if (step.skipUnless && !anyVisible(step.skipUnless)) {
        if (Date.now() - started < SKIP_AFTER_MS) { timer = window.setTimeout(look, 120); return; }
        dispatch({ type: "skip" });                   // this use case's page or demo data is not there yet
        return;
      }
      const el = findTarget(step, Date.now() - started > FALLBACK_AFTER_MS);
      if (!el && Date.now() - started < FIND_TIMEOUT_MS) { timer = window.setTimeout(look, 120); return; }
      if (el) {
        scrollToTarget(el);
        if (step.capturesDevice) {
          const link = el.querySelector<HTMLAnchorElement>('a[href^="/devices/"]');
          if (link) dispatch({ type: "device", path: link.getAttribute("href") ?? "" });
        }
      }
      setTarget({ step: step.id, el });
    };
    let timer = window.setTimeout(look, 0);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [here, step, dispatch]);

  const el = target?.step === step.id ? target.el : null;
  const ready = here && target?.step === step.id;

  // 3. Track the target's position (scroll, resize, layout shifts from late data).
  useEffect(() => {
    if (!ready) return;
    let frame = 0;
    const measure = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const r = el && el.isConnected ? toRect(el.getBoundingClientRect()) : null;
        setRect(r);
        const pop = card.current?.getBoundingClientRect();
        const vp = { width: window.innerWidth, height: window.innerHeight };
        setPlace(r ? placePopover(r, vp, { width: pop?.width ?? 352, height: pop?.height ?? 200 })
          : vp.width < 768 ? { mode: "sheet" } : { mode: "popover", top: Math.max(16, (vp.height - (pop?.height ?? 200)) / 2), left: Math.max(16, (vp.width - (pop?.width ?? 352)) / 2) });
      });
    };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    if (el) ro?.observe(el);
    if (card.current) ro?.observe(card.current);
    window.addEventListener("scroll", measure, { passive: true, capture: true });
    window.addEventListener("resize", measure);
    return () => {
      cancelAnimationFrame(frame);
      ro?.disconnect();
      window.removeEventListener("scroll", measure, { capture: true });
      window.removeEventListener("resize", measure);
    };
  }, [ready, el]);

  // 4. Focus the primary button on each step so Enter keeps going (once the card is placed and visible).
  const placed = place != null;
  useEffect(() => {
    if (ready && placed) nextBtn.current?.focus({ preventScroll: true });
  }, [ready, placed, index]);

  const next = useCallback(() => (last ? onFinish() : dispatch({ type: "next" })), [last, onFinish, dispatch]);

  // 5. Keyboard: Escape exits, arrows move.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const a = keyAction(e.key, isTyping(e.target));
      if (!a) return;
      e.preventDefault();
      if (a.type === "next") next(); else dispatch(a);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [next, dispatch]);

  const progress = progressLabel(index, total);
  const sheet = place?.mode === "sheet";

  return (
    <>
      <p className="sr-only" aria-live="polite" aria-atomic="true">
        {ready ? `Tour, ${progress}: ${step.title}. ${step.body}` : `Tour, ${progress}: loading ${step.title}.`}
      </p>

      {ready && rect && (
        <div aria-hidden data-tour-spotlight
          className="pointer-events-none fixed z-[55] rounded-lg ring-2 ring-accent ring-offset-2 ring-offset-surface transition-[top,left,width,height] duration-200 motion-reduce:transition-none"
          style={{
            top: rect.top - PAD, left: rect.left - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2,
            boxShadow: "0 0 0 9999px color-mix(in srgb, var(--color-ink) 45%, transparent)",
          }} />
      )}

      <div ref={card} role="dialog" aria-modal="false" aria-roledescription={demo ? DEMO_TOUR_NAME : TOUR_NAME} aria-labelledby={titleId} aria-describedby={bodyId} data-tour-card
        className={cx(
          "fixed z-[60] border border-line bg-surface shadow-pop",
          sheet ? "inset-x-0 bottom-0 rounded-t-lg px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3"
            : "w-[22rem] max-w-[calc(100vw-2rem)] rounded-lg px-4 py-3",
          !place && "invisible",
        )}
        style={place?.mode === "popover" ? { top: place.top, left: place.left } : undefined}>
        {sheet && <div aria-hidden className="mx-auto mb-2 h-1 w-10 rounded-full bg-line-strong" />}
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs font-medium text-accent-strong tabular-nums">{progress}{demo && <span className="ml-2 font-normal text-ink-muted">· {SAMPLE_LABEL}</span>}</p>
          <div className="-mr-2 flex items-center gap-1">
            {!API_CONFIGURED && (
              <Button variant="ghost" size="sm" onClick={() => resetDemo(mode)} className="h-10 md:h-8"
                title="Clear the demo's changes in this browser and start again from Home">Reset demo</Button>
            )}
            <Button variant="ghost" size="sm" onClick={() => dispatch({ type: "exit" })} aria-label="Exit tour"
              className="h-10 md:h-8">Exit</Button>
          </div>
        </div>
        <h2 id={titleId} className="mt-1 text-base font-semibold text-ink">{step.title}</h2>
        <p id={bodyId} className="mt-1 text-sm text-ink-muted">{ready ? step.body : "Loading this page…"}</p>
        {demo && (
          <div className="mt-2">
            <button type="button" onClick={toggleNotes} aria-expanded={notesOn} aria-controls={`${bodyId}-notes`}
              className="text-xs font-medium text-accent-strong underline-offset-2 hover:underline">
              {notesOn ? "Hide presenter notes" : "Presenter notes"}
            </button>
            {notesOn && step.notes && (
              <div id={`${bodyId}-notes`} data-presenter-notes className="mt-1 rounded-md bg-canvas px-3 py-2 text-sm text-ink">
                <p><span className="font-semibold">Say: </span>{step.notes.say}</p>
                <p className="mt-1"><span className="font-semibold">Ask: </span>{step.notes.ask}</p>
              </div>
            )}
          </div>
        )}
        <div className="mt-3 flex items-center gap-2">
          <ol aria-hidden className="mr-auto flex gap-1">
            {steps.map((s, i) => (
              <li key={s.id} className={cx("h-1.5 w-1.5 rounded-full", i === index ? "bg-accent" : i < index ? "bg-ink-faint" : "bg-line-strong")} />
            ))}
          </ol>
          <Button onClick={() => dispatch({ type: "back" })} disabled={index === 0}>Back</Button>
          <Button ref={nextBtn} variant="primary" onClick={next}>{last ? "Finish" : "Next"}</Button>
        </div>
      </div>
    </>
  );
}
