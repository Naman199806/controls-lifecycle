/**
 * Guided demo tour: pure step machine and helpers (no React, no DOM), so they are unit-tested.
 * The tour only shows and navigates; it never changes data.
 */

export interface TourContext {
  /** Device page found from the dashboard's top risk row, e.g. "/devices/Local". */
  devicePath: string | null;
}

export interface TourStep {
  id: string;
  title: string;
  /** One or two plain sentences. */
  body: string;
  /** Where the step lives. Query params listed here must match; others are ignored. */
  path: string | ((ctx: TourContext) => string);
  /** CSS selectors, tried in order; the first visible match is highlighted. */
  target: string[];
  /** When set, the highlighted element's first device link becomes the tour's device. */
  capturesDevice?: boolean;
  /** The step shows only when this page exists (a feature another brief is still building). */
  requires?: string;
  /**
   * The step is skipped (in the direction the visitor was going) when none of these selectors shows up on its page
   * in time: a use case whose demo data is not there yet. Unset: the step always shows.
   */
  skipUnless?: string[];
  /**
   * A read-only lookup the step runs once its page is open: type `value` into the first visible `field` and
   * submit that field's form (for example, asking Troubleshoot about a fault code). Never used to save anything.
   */
  fill?: { field: string; value: string };
  /** Presenter notes (the sales demo, brief 286): what to say, and the question to ask. Shown behind a toggle. */
  notes?: { say: string; ask: string };
}

export interface TourState {
  status: "idle" | "running";
  index: number;
  device: string | null;
  /** The way the visitor last moved: a missing step is skipped the same way. */
  dir?: 1 | -1;
}

export type TourAction =
  | { type: "start" }
  | { type: "next" }
  | { type: "back" }
  | { type: "exit" }
  | { type: "goto"; index: number }
  | { type: "skip" }
  | { type: "device"; path: string };

export const IDLE: TourState = { status: "idle", index: 0, device: null };
/** Demo default when the dashboard's top risk link can't be read. */
export const DEFAULT_DEVICE_PATH = "/devices/Local";
export const SEEN_KEY = "racklore.tour.seen";

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n));

export function reduce(state: TourState, action: TourAction, total: number): TourState {
  if (action.type === "start") return { status: "running", index: 0, device: state.device };
  if (state.status !== "running") return state;
  switch (action.type) {
    case "next":
      return state.index >= total - 1 ? IDLE : { ...state, index: state.index + 1, dir: 1 };
    case "back":
      return state.index <= 0 ? state : { ...state, index: state.index - 1, dir: -1 };
    case "skip": {
      // Keep going the way the visitor was going; a missing first step is skipped forward, a missing last one ends.
      const dir = state.dir ?? 1;
      const to = state.index + dir;
      if (to >= total) return IDLE;
      if (to < 0) return total > 1 ? { ...state, index: Math.min(state.index + 1, total - 1), dir: 1 } : IDLE;
      return { ...state, index: to, dir };
    }
    case "goto":
      return { ...state, index: clamp(action.index, 0, total - 1) };
    case "exit":
      return IDLE;
    case "device": {
      const path = devicePathFrom(action.path);
      return path ? { ...state, device: path } : state;
    }
  }
}

/** A same-site "/devices/<name>" path without query or hash, else null. */
export function devicePathFrom(href: string | null | undefined): string | null {
  if (!href) return null;
  const path = href.split(/[?#]/)[0];
  return /^\/devices\/[^/]+$/.test(path) ? path : null;
}

/** The steps to show: optional steps only when the page they need exists. */
export function activeSteps(steps: TourStep[], exists: (path: string) => boolean): TourStep[] {
  return steps.filter((s) => !s.requires || exists(s.requires));
}

/** A probed page exists when it answers below 400; a 404 or a failed request means it does not. */
export function routeFound(status: number | null | undefined): boolean {
  return status != null && status >= 200 && status < 400;
}

export function stepPath(step: TourStep, ctx: TourContext): string {
  return typeof step.path === "function" ? step.path(ctx) : step.path;
}

const normPath = (p: string) => {
  let out = p;
  try { out = decodeURIComponent(p); } catch { /* keep raw */ }
  return out.replace(/\/+$/, "") || "/";
};

/** True when the current location already is the step's page (path + the step's own query params). */
export function routeMatches(target: string, current: { pathname: string; search: string }): boolean {
  const [path, query = ""] = target.split("?");
  if (normPath(path) !== normPath(current.pathname)) return false;
  const want = new URLSearchParams(query);
  const have = new URLSearchParams(current.search);
  for (const [k, v] of want) if (have.get(k) !== v) return false;
  return true;
}

export function progressLabel(index: number, total: number): string {
  return `Step ${index + 1} of ${total}`;
}

/** Escape always exits; arrows move unless the user is typing in a field. */
export function keyAction(key: string, typing: boolean): TourAction | null {
  if (key === "Escape") return { type: "exit" };
  if (typing) return null;
  if (key === "ArrowRight") return { type: "next" };
  if (key === "ArrowLeft") return { type: "back" };
  return null;
}

/** `?tour=1` in the address bar. It is typed by hand, so it also works when a real API is configured. */
export function startRequested(search: string): boolean {
  return new URLSearchParams(search).get("tour") === "1";
}

export type TourMode = "first-day" | "demo";

/** Which tour the address bar asks for: `?tour=1` the first-day tour, `?tour=demo` the sales demo. */
export function tourModeRequested(search: string): TourMode | null {
  const v = new URLSearchParams(search).get("tour");
  return v === "demo" ? "demo" : v === "1" ? "first-day" : null;
}

export function readSeen(storage: Pick<Storage, "getItem"> | undefined): boolean {
  try {
    return storage?.getItem(SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeSeen(storage: Pick<Storage, "setItem"> | undefined): void {
  try {
    storage?.setItem(SEEN_KEY, "1");
  } catch {
    /* private mode or storage disabled: the tour just isn't remembered */
  }
}

export interface Rect { top: number; left: number; width: number; height: number }
export type Placement = { mode: "sheet" } | { mode: "popover"; top: number; left: number };

/** Below `md` (768px) the step card is a bottom sheet; otherwise a popover beside the target. */
export function placePopover(target: Rect, viewport: { width: number; height: number }, pop: { width: number; height: number }): Placement {
  if (viewport.width < 768) return { mode: "sheet" };
  const gap = 12;
  const margin = 16;
  const maxTop = viewport.height - margin - pop.height;
  const below = target.top + target.height + gap;
  const above = target.top - gap - pop.height;
  const top = below <= maxTop ? below : above >= margin ? above : maxTop;
  const left = clamp(target.left, margin, viewport.width - margin - pop.width);
  return { mode: "popover", top: clamp(top, margin, Math.max(margin, maxTop)), left };
}
