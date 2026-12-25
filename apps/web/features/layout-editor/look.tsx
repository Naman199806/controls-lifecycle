"use client";
/**
 * Brief 352: what is drawn on an item's box: a machine's shape from above, the mark of a size that is a guess, its service
 * space, and the look of each floor part. The canvas draws it with the item, on the floor and while it is dragged.
 * Decoration only.
 */
import type { Shape } from "@/features/machine-models/shape";
import { topView } from "./art";
import { bounds } from "./logic";
import { grown } from "./sizes";
import type { Item, Part, Point } from "./types";

const points = (p: readonly Point[]) => p.map((q) => q.join(",")).join(" ");
const line = { vectorEffect: "non-scaling-stroke" } as const;

/** In a unit square laid over the item's footprint. */
function PartLook({ part }: { part: Part }) {
  const stroke = "fill-none stroke-ink-muted";
  if (part === "column") return <path d="M0 0L1 1M1 0L0 1" className="stroke-surface" {...line} />;
  if (part === "door") return <><path d="M0 0.5V-4" className={stroke} {...line} /><path d="M0 -4Q1 -3 1 0.5" className={stroke} strokeDasharray="3 3" {...line} /></>;
  if (part === "aisle") return <path d="M0 0.05H1M0 0.95H1" fill="none" className="stroke-accent-strong" strokeWidth={3} {...line} />;
  if (part === "guard") return <rect width={1} height={1} className={stroke} strokeWidth={3} strokeDasharray="2 4" {...line} />;
  if (part === "workplace") return <><circle cx={0.5} cy={0.36} r={0.16} className={stroke} {...line} /><path d="M0.2 0.85Q0.5 0.4 0.8 0.85" className={stroke} {...line} /></>;
  if (part === "cabinet") return <path d="M0 0.75H1M0.5 0.75V1" className="stroke-surface" {...line} />;
  return <path d="M0.25 0V1M0.5 0V1M0.75 0V1" className={stroke} {...line} />;
}

export function Look({ item, shape, px }: { item: Item; shape: Shape | null; px: number }) {
  const ring = item.footprint;
  if (ring.length < 3 || (item.kind !== "machine" && !item.part)) return null;
  // The footprint's first, second and last corner span it: a unit square mapped onto them turns with the item.
  const [o, x, y] = [ring[0], ring[1], ring[ring.length - 1]];
  const matrix = `matrix(${x[0] - o[0]} ${x[1] - o[1]} ${y[0] - o[0]} ${y[1] - o[1]} ${o[0]} ${o[1]})`;
  const b = bounds(ring);
  const guess = item.kind === "machine" && item.size_source === "guess";
  return (
    <g aria-hidden="true" className="pointer-events-none" data-look={item.part ?? (item.kind === "machine" ? shape ?? "block" : undefined)} data-guess={guess || undefined}>
      {item.part && <g transform={matrix}><PartLook part={item.part} /></g>}
      {item.kind === "machine" && (
        <g transform={matrix} className="fill-none stroke-ink-muted">
          {topView(shape).map((f, n) => (f.round
            ? <ellipse key={n} cx={f.x + f.w / 2} cy={f.y + f.h / 2} rx={f.w / 2} ry={f.h / 2} {...line} />
            : <rect key={n} x={f.x} y={f.y} width={f.w} height={f.h} {...line} />))}
        </g>
      )}
      {guess && <polygon points={points(ring)} className="fill-none stroke-surface" strokeWidth={2} strokeDasharray="4 4" {...line} />}
      {guess && b.w / px > 48 && b.d / px > 24 && (
        <text x={b.x + 4 * px} y={b.y + 13 * px} fontSize={11 * px} strokeWidth={3 * px} paintOrder="stroke" className="fill-ink stroke-surface">guess</text>
      )}
      {item.kind === "machine" && (item.clear_mm ?? 0) > 0 && (
        <polygon data-clear points={points(grown(item, item.clear_mm!))} className="fill-none stroke-accent-strong" strokeDasharray="8 6" {...line} />
      )}
    </g>
  );
}

/** The shape alone, for the list of machines. */
export function ShapeIcon({ shape, w, d }: { shape: Shape | null; w: number; d: number }) {
  const k = Math.max(w, d) || 1;
  return (
    <svg aria-hidden viewBox={`${-(k - w) / 2 / k} ${-(k - d) / 2 / k} 1 1`} className="size-8 shrink-0">
      <g transform={`scale(${w / k} ${d / k})`} className="fill-none stroke-ink-muted">
        <rect width={1} height={1} className="fill-accent-soft stroke-accent-strong" {...line} />
        {topView(shape).map((f, n) => (f.round
          ? <ellipse key={n} cx={f.x + f.w / 2} cy={f.y + f.h / 2} rx={f.w / 2} ry={f.h / 2} {...line} />
          : <rect key={n} x={f.x} y={f.y} width={f.w} height={f.h} {...line} />))}
      </g>
    </svg>
  );
}
