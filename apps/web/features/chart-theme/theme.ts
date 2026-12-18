/** Brief 249: the ONE place chart colours and marks are decided. Today it reads the tokens in app/globals.css;
 *  when 248's tokens land only the `TOKEN` table below changes (the CSS variable names and, for the checks, the hex mirror). */
import { definitionOf } from "../metric-source/definitions";

/** Each role: the CSS variable the browser paints with, and its hex (used only by the colour-blind check and
 *  by tests that compare it with globals.css). */
export const TOKEN = {
  info: { css: "var(--color-info)", hex: "#2559ad", token: "--color-info" },
  accent: { css: "var(--color-accent)", hex: "#e8890c", token: "--color-accent" },
  ink: { css: "var(--color-ink)", hex: "#121820", token: "--color-ink" },
  slate: { css: "var(--color-ink-muted)", hex: "#556171", token: "--color-ink-muted" },
  faint: { css: "var(--color-ink-faint)", hex: "#5f6b7a", token: "--color-ink-faint" },
  warn: { css: "var(--color-danger)", hex: "#a82a22", token: "--color-danger" },
  good: { css: "var(--color-success)", hex: "#17703c", token: "--color-success" },
  grid: { css: "var(--color-line)", hex: "#dde1e7", token: "--color-line" },
  surface: { css: "var(--color-surface)", hex: "#ffffff", token: "--color-surface" },
} as const;

/** At most four series colours (faint left the set when 248 darkened it to near slate), in the order they are handed out. The warning colour is never one of them:
 *  red is only ever "worse". Chosen so every pair stays apart under protan, deutan and tritan vision. */
export const SERIES_ROLES = ["info", "accent", "ink", "slate"] as const;
export const MAX_SERIES = SERIES_ROLES.length;
export const SERIES_COLORS: string[] = SERIES_ROLES.map((r) => TOKEN[r].css);
export const SERIES_HEX: string[] = SERIES_ROLES.map((r) => TOKEN[r].hex);

/** Marks that tell series apart without colour, so a legend-free chart still reads in greyscale. */
export const SERIES_DASH = [undefined, "6 3", "2 3", "8 3 2 3", "1 4"] as const;

export type Tone = "good" | "warn" | "neutral";

/** Is `value` worse than `goal` for this KPI? Direction comes from the KPI library (224): up is better for OEE,
 *  down is better for downtime. */
export function toneAgainst(kpi: string | undefined, value: number | null | undefined, goal: number | null | undefined): Tone {
  if (!kpi || value == null || goal == null) return "neutral";
  const dir = definitionOf(kpi).direction;
  if (value === goal) return "good";
  return (dir === "up" ? value > goal : value < goal) ? "good" : "warn";
}

/** Is a change for the better? A rise is bad for a "down" KPI. */
export function toneOfChange(kpi: string | undefined, delta: number | null | undefined): Tone {
  if (!kpi || delta == null || delta === 0) return "neutral";
  const dir = definitionOf(kpi).direction;
  return (dir === "up" ? delta > 0 : delta < 0) ? "good" : "warn";
}

/** The paint for a mark: warning colour when worse, otherwise the series colour. Good is NOT painted green:
 *  only "worse" is called out, so the eye lands on what needs action. */
export const markColor = (tone: Tone, series: string): string => (tone === "warn" ? TOKEN.warn.css : series);

/** Event markers drawn on time charts (changeovers, PM, line book changes, projects starting). */
export type AnnotationKind = "changeover" | "pm" | "book" | "project";
export const ANNOTATION: Record<AnnotationKind, { label: string; glyph: string }> = {
  changeover: { label: "Changeover", glyph: "C" },
  pm: { label: "PM", glyph: "P" },
  book: { label: "Line book change", glyph: "B" },
  project: { label: "Project start", glyph: "J" },
};
