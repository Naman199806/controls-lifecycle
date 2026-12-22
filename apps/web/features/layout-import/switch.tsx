"use client";
import type { FloorPlan } from "./use-floor-plan";
import type { Underlay } from "./types";

/** The drawing as an SVG image, faint: as an image nothing in it can run or be clicked. */
export function UnderlayImage({ underlay: u }: { underlay: Underlay }) {
  return (
    <image data-floor-plan href={u.href} x={u.x} y={u.y} width={u.width} height={u.height} preserveAspectRatio="none" opacity={0.5}
      transform={u.rotation ? `rotate(${u.rotation} ${u.x} ${u.y})` : undefined} className="pointer-events-none" />
  );
}

export function FloorPlanSwitch({ plan }: { plan: FloorPlan }) {
  if (!plan.available) return null;
  if (plan.failed) return <span className="text-xs text-ink-muted">The floor plan drawing could not be loaded.</span>;
  return (
    <label className="inline-flex min-h-11 items-center gap-1.5 text-xs text-ink md:min-h-0">
      <input type="checkbox" checked={plan.shown} onChange={plan.toggle} />
      Show floor plan
    </label>
  );
}
