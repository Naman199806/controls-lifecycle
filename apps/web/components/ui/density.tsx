"use client";
/**
 * Density (brief 248): comfortable or compact, one choice per person, kept in this browser. Compact tightens
 * tables and lists from md up; the floor phone always keeps full-size targets (see globals.css).
 * <DensityApplier /> sits inside PageHeader, so every page applies the saved choice; <DensitySwitch /> is the control
 * for Me > Settings.
 */
import { useEffect, useSyncExternalStore } from "react";

export type Density = "comfortable" | "compact";
export const DENSITY_KEY = "cl.density.v1";
const EVENT = "cl:density";

export function readDensity(): Density {
  try { return window.localStorage.getItem(DENSITY_KEY) === "compact" ? "compact" : "comfortable"; } catch { return "comfortable"; }
}
function apply(d: Density) {
  if (d === "compact") document.documentElement.dataset.density = "compact";
  else delete document.documentElement.dataset.density;
}
export function setDensity(d: Density) {
  try { window.localStorage.setItem(DENSITY_KEY, d); } catch { /* private mode: applies for this visit only */ }
  apply(d);
  window.dispatchEvent(new Event(EVENT));
}
function subscribe(cb: () => void) {
  window.addEventListener(EVENT, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(EVENT, cb); window.removeEventListener("storage", cb); };
}
export function useDensity(): Density {
  return useSyncExternalStore(subscribe, readDensity, () => "comfortable");
}

export function DensityApplier() {
  const d = useDensity();
  useEffect(() => apply(d), [d]);
  return null;
}

const OPTIONS: Array<{ value: Density; label: string; hint: string }> = [
  { value: "comfortable", label: "Comfortable", hint: "More room in tables and lists" },
  { value: "compact", label: "Compact", hint: "More rows on a laptop screen. Phones keep large targets" },
];

export function DensitySwitch() {
  const d = useDensity();
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold text-ink">Density</legend>
      <div className="flex flex-wrap gap-2">
        {OPTIONS.map((o) => (
          <label key={o.value} className="flex min-h-11 cursor-pointer items-start gap-2 rounded-md border border-line-strong bg-surface px-3 py-2 text-sm has-[:checked]:border-focus has-[:checked]:bg-accent-soft">
            <input type="radio" name="density" value={o.value} checked={d === o.value} onChange={() => setDensity(o.value)} className="mt-1" />
            <span><span className="block font-medium text-ink">{o.label}</span><span className="block text-xs text-ink-muted">{o.hint}</span></span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
