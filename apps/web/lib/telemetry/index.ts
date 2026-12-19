/** Brief 279: the shared reporter and the one call that installs it in the browser. */
import { API_CONFIGURED, api } from "@/lib/api";
import { createReporter, type Payload } from "./report";

export { pathTemplate, scrubText } from "./scrub";
export { createReporter } from "./report";

const reporter = createReporter({
  send: (p: Payload) => api.post("/telemetry/web", { body: p, retry: { retries: 0 } } as never),
  enabled: () => API_CONFIGURED && typeof window !== "undefined",
});

/** Report one caught error (an error boundary, a failed save). Returns whether it was queued. */
export const reportError = reporter.reportError;
export const flushTelemetry = reporter.flush;

let installed = false;
/** Listen for uncaught errors and unhandled rejections, record the page's load time, flush every 10 s and on hide. */
export function installTelemetry(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("error", (ev) => reporter.reportError(ev.error ?? ev.message));
  window.addEventListener("unhandledrejection", (ev) => reporter.reportError(ev.reason));
  window.addEventListener("pagehide", () => void reporter.flush());
  window.addEventListener("load", () => {
    const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
    if (nav) reporter.reportTiming(location.pathname, nav.loadEventStart > 0 ? nav.loadEventStart : nav.duration);
  });
  setInterval(() => void reporter.flush(), 10_000);
}
