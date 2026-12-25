/** The floor itself, in SVG: background, zones, walls, conveyors with their direction and buffer fill. Machines, labels
 *  and buffer texts are HTML on top (see line-map.tsx) so their text stays readable at every zoom. */
import { UnderlayImage } from "../layout-import/switch";
import type { Underlay } from "../layout-import/types";
import { along, bufferFill, linkPath, points, type View } from "./geometry";
import type { LiveMachine } from "../live/types";
import type { Layout, LayoutItem } from "./types";

/** What a floor part looks like on the map (brief 352); a plain wall or area keeps its own look. */
const PART: Record<string, string> = {
  column: "fill-ink-muted stroke-ink-muted", door: "fill-surface stroke-ink", aisle: "fill-surface-sunken stroke-accent-strong",
  guard: "fill-none stroke-ink-muted", workplace: "fill-surface stroke-ink-muted", cabinet: "fill-line-strong stroke-ink",
  storage: "fill-surface-sunken stroke-ink-muted",
};

const SHAPE: Record<LayoutItem["kind"], string> = {
  zone: "fill-accent-soft stroke-accent-strong",
  wall: "fill-line-strong stroke-line-strong",
  conveyor: "fill-surface-sunken stroke-line-strong",
  machine: "fill-surface stroke-line-strong",
  label: "fill-none stroke-none",
};

export function Drawing({ layout, view, liveByItem, underlay }: {
  layout: Layout; view: View; liveByItem: ReadonlyMap<string, LiveMachine>; underlay?: Underlay | null;
}) {
  const items = new Map(layout.items.map((i) => [i.id, i]));
  return (
    <svg aria-hidden className="absolute inset-0 h-full w-full">
      <g transform={`translate(${view.tx} ${view.ty}) scale(${view.scale})`}>
        <rect data-background width={layout.width_mm} height={layout.depth_mm} className="fill-surface stroke-line" vectorEffect="non-scaling-stroke" />
        {underlay && <UnderlayImage underlay={underlay} />}
        {[...layout.items].sort((a, b) => a.z - b.z).map((i) => (
          <polygon key={i.id} data-kind={i.kind} points={points(i.footprint)} className={(i.part && PART[i.part]) || SHAPE[i.kind]} strokeWidth={i.part === "guard" ? 2 : 1}
            strokeDasharray={i.kind === "zone" ? "6 4" : undefined} vectorEffect="non-scaling-stroke" />
        ))}
        {layout.links.map((link) => {
          const path = linkPath(link, items);
          if (!path) return null;
          const fill = bufferFill(link.buffer_units, liveByItem.get(link.from_item), liveByItem.get(link.to_item));
          const mid = along(path, 0.5);
          return (
            <g key={link.id} data-link={link.kind}>
              <polyline points={points(path)} fill="none" className="stroke-line-strong" strokeWidth={2}
                strokeDasharray={link.kind === "product" ? undefined : "4 4"} vectorEffect="non-scaling-stroke" />
              {fill?.share != null && (
                <polyline data-buffer-fill points={points(along(path, fill.share).done)} fill="none" className="stroke-accent" strokeWidth={6}
                  vectorEffect="non-scaling-stroke" />
              )}
              {/* The arrow keeps its size on screen: undo the drawing's scale. */}
              <path data-direction d="M -6 -7 L 8 0 L -6 7 Z" className="fill-ink"
                transform={`translate(${mid.at[0]} ${mid.at[1]}) rotate(${mid.deg}) scale(${1 / view.scale})`} />
            </g>
          );
        })}
      </g>
    </svg>
  );
}
