/** Pure rules of the plant map (brief 316): where a line's drawing sits inside its outline, the words on a line, and
 *  which outline goes to which line. Plan units are millimetres, origin top-left, y down. */
import { bounds, type Box, type Point } from "../line-map/geometry";
import { MAP_STATES, type MapState } from "../line-map/state";
import type { LineStateRow, Outline, Place, PlantMapLine } from "./types";

export const mapState = (state: string | undefined): MapState =>
  state === "running" || state === "stopped" || state === "faulted" || state === "idle" ? state : "nodata";

export const BAND_WORD: Record<string, string> = { high: "high", middle: "", low: "low", none: "" };

export function oeeText(oee: number | null | undefined, band: string): string {
  if (oee == null) return "OEE: none yet";
  const word = BAND_WORD[band];
  return `OEE ${Math.round(oee * 100)}%${word ? ` (${word})` : ""}`;
}

/** Everything about the line box in one sentence, for its tooltip. */
export function lineSentence(line: PlantMapLine, state: LineStateRow | undefined): string {
  const parts = [`${line.name}: ${MAP_STATES[mapState(state?.state)].label}`, oeeText(line.oee, line.oee_band)];
  if (line.marks.length) parts.push(`not compared: ${line.marks.join("; ")}`);
  return parts.join(", ");
}

/** The bounding box of an outline on the plan. */
export const outlineBox = (footprint: ReadonlyArray<ReadonlyArray<number>>): Box => bounds(footprint as ReadonlyArray<Point>);

/**
 * A line's published layout fitted into its outline, keeping its proportions, in the outline's own coordinates
 * (0,0 = the box's top-left). Turned a quarter when the outline stands upright and the layout lies flat, or the reverse.
 */
export function fitDrawing(box: Box, drawing: NonNullable<PlantMapLine["drawing"]>, inset = 0.06):
  { kind: string; points: Point[] }[] {
  const turn = (box.h > box.w) !== (drawing.depth_mm > drawing.width_mm);
  const width = turn ? drawing.depth_mm : drawing.width_mm, depth = turn ? drawing.width_mm : drawing.depth_mm;
  const scale = Math.min((box.w * (1 - 2 * inset)) / width, (box.h * (1 - 2 * inset)) / depth);
  if (!(scale > 0)) return [];
  const dx = (box.w - width * scale) / 2, dy = (box.h - depth * scale) / 2;
  return drawing.shapes.map((s) => ({
    kind: s.kind,
    points: s.footprint.map(([x, y]) => {
      const [u, v] = turn ? [drawing.depth_mm - y, x] : [x, y];
      return [dx + u * scale, dy + v * scale] as Point;
    }),
  }));
}

/** The drawing's size in its own units, from its viewBox. */
export function svgSize(svg: string): [number, number] | null {
  const m = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

/** A line width in the drawing's units that shows about a pixel wide. In steps, so a small zoom keeps the same image. */
export const lineWidth = (pxPerUnit: number): number => Number((2 ** (Math.round(2 * Math.log2(1.25 / pxPerUnit)) / 2)).toPrecision(3));

/** The background made by the server, as an image address: an <img> never runs anything. An SVG shown as an image
 *  ignores "keep the line one pixel wide", which leaves a plan drawn in millimetres too thin to see (briefs 317, 324):
 *  `line` sets the widths in the drawing's units instead, walls twice as wide. */
export function backgroundHref(svg: string, line?: number): string | null {
  if (!svg.startsWith("<svg")) return null;
  const whole = line && svg.endsWith("</svg>")
    ? `${svg.slice(0, -"</svg>".length)}<style>path{vector-effect:none!important;stroke-width:${line}px!important}path.wall{stroke-width:${line * 2}px!important}</style></svg>`
    : svg;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(whole.replaceAll("currentColor", "gray"))}`;
}

/** Outline key -> chosen line id, starting from the names the drawing matched. */
export const proposedChoices = (outlines: ReadonlyArray<Outline>): Record<string, string> =>
  Object.fromEntries(outlines.map((o) => [o.key, o.line_id ?? ""]));

/** Choosing a line for one outline takes it away from any other: a line is placed once. */
export function choose(choices: Record<string, string>, key: string, lineId: string): Record<string, string> {
  const next = Object.fromEntries(Object.entries(choices).map(([k, v]) => [k, lineId && v === lineId ? "" : v]));
  next[key] = lineId;
  return next;
}

export const placesFor = (outlines: ReadonlyArray<Outline>, choices: Record<string, string>): Place[] =>
  outlines.flatMap((o) => (choices[o.key] ? [{ line_id: choices[o.key], footprint: o.footprint }] : []));
