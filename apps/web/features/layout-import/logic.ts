/** Brief 317: the import screen's rules, pure and unit-tested. Everything sent on is in millimetres. */
import { ApiError } from "../../lib/api/client";
import { emptyDrawing } from "../layout-editor/logic";
import { backgroundHref } from "../plant-map/logic";
import type { Drawing } from "../layout-editor/types";
import type { Background, Choices, Confirmed, ConfirmBody, Pending, Preview, PreviewItem } from "./types";

export const MAX_FILE_MB = 20;
export const UNITS = ["mm", "cm", "m", "in", "ft"] as const;
const DWG = "This is a DWG file, which cannot be read. In AutoCAD or the free DWG TrueView, use Save As, choose ASCII DXF, and upload that file.";

/** Why a chosen file is not sent at all, or null. */
export function fileProblem(name: string, size: number): string | null {
  const ext = name.slice(name.lastIndexOf(".")).toLowerCase();
  if (ext === ".dwg") return DWG;
  if (ext !== ".dxf") return "This is not a DXF drawing. Ask for the floor plan as an ASCII DXF export from the CAD program.";
  if (size > MAX_FILE_MB * 1024 * 1024) return `This drawing is too large (above ${MAX_FILE_MB} MB). Export only the line's area and try again.`;
  return null;
}

/** The server's refusal of a drawing in plain words; null for failures that are not about the file. */
export function explain(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  if (e.status === 413) return `This drawing is too large: ${e.message}. Export only the line's area and try again.`;
  if (e.status === 422 || e.code.startsWith("PARSER_CAD")) return `That drawing could not be read: ${e.message}.`;
  return null;
}

export const initialChoices = (items: readonly PreviewItem[]): Choices =>
  Object.fromEntries(items.map((i) => [i.key, { use: i.suggested, machine: i.machine_id ?? "" }]));

/** A machine stands in one place: choosing it for one footprint takes it from any other, and ticks this one. */
export function chooseMachine(choices: Choices, key: string, machine: string): Choices {
  const next = Object.fromEntries(Object.entries(choices).map(([k, c]) => [k, machine && c.machine === machine ? { ...c, machine: "" } : c]));
  next[key] = { use: machine ? true : choices[key].use, machine };
  return next;
}

/** How much bigger the drawing really is than it was read, from two picked points and the distance between them. */
export function scaleBetween(a: [number, number], b: [number, number], realMm: number): number | null {
  const read = Math.hypot(b[0] - a[0], b[1] - a[1]);
  return read > 0 && Number.isFinite(realMm) && realMm > 0 ? realMm / read : null;
}

const scaled = (v: number, k: number) => Math.round(v * k * 10) / 10;

export function confirmBody(size: { width_mm: number; height_mm: number }, items: readonly PreviewItem[], choices: Choices, k: number): ConfirmBody {
  return {
    width_mm: scaled(size.width_mm, k), height_mm: scaled(size.height_mm, k),
    items: items.filter((i) => choices[i.key]?.use).map((i) => ({
      kind: i.kind, machine_id: choices[i.key].machine || null, label: i.name, rotation_deg: i.rotation_deg, height_mm: i.height_mm,
      footprint_mm: i.footprint_mm.map(([x, y]) => [scaled(x, k), scaled(y, k)] as [number, number]),
    })),
  };
}

/** The layout draft to save: what was confirmed, with the plant's drawing behind it at the same scale. */
export function draftFrom(c: Confirmed, documentId: string | null, k: number, fileName: string): Drawing {
  return {
    ...emptyDrawing(c.width_mm, c.depth_mm),
    note: `Imported from ${fileName}`.slice(0, 300),
    background: documentId ? { document_id: documentId, x_mm: 0, y_mm: 0, rotation_deg: 0, mm_per_unit: k } : null,
    items: c.items.map((i) => ({
      ...i, footprint: i.footprint as [number, number][], kind: i.kind as Drawing["items"][number]["kind"], machine_id: i.machine_id ?? null,
    })),
  };
}

/** The drawing's size in its own units, from its viewBox. */
export function svgSize(svg: string): [number, number] | null {
  const m = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

/** The drawing as an image address. An SVG shown as an image ignores "keep the line one pixel wide", which leaves a
 *  plan drawn in millimetres too thin to see: the line widths are set from the drawing's size instead. */
export function planHref(svg: string): string | null {
  const size = svgSize(svg);
  if (!size || !svg.startsWith("<svg") || !svg.endsWith("</svg>")) return null;
  const line = Math.max(1, Math.round(Math.max(...size) / 700));
  const widths = `<style>path{vector-effect:none!important;stroke-width:${line}px!important}path.wall{stroke-width:${line * 2}px!important}</style>`;
  return backgroundHref(svg.slice(0, -"</svg>".length) + widths + "</svg>");
}

export function underlayBox(svg: string, bg: Background): { x: number; y: number; width: number; height: number; rotation: number } | null {
  const size = svgSize(svg);
  if (!size) return null;
  const k = bg.mm_per_unit ?? 1;
  return { x: bg.x_mm ?? 0, y: bg.y_mm ?? 0, width: size[0] * k, height: size[1] * k, rotation: bg.rotation_deg ?? 0 };
}

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
const key = (lineId: string) => `cl.layout-import.${lineId}`;

/** A large drawing is read by the worker: its job is remembered so the person can leave the page and come back. */
export function savePending(lineId: string, pending: Pending | null, store: Store): void {
  try {
    if (pending) store.setItem(key(lineId), JSON.stringify(pending));
    else store.removeItem(key(lineId));
  } catch {}
}

export function loadPending(lineId: string, store: Store): Pending | null {
  try {
    const p = JSON.parse(store.getItem(key(lineId)) ?? "null") as Pending | null;
    return p && typeof p.jobId === "string" && typeof p.fileName === "string" ? p : null;
  } catch {
    return null;
  }
}

export type { Preview };
