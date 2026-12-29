/** What the page shows from a run: what stands after the undos, and the figures in words. */
import type { Report, TapKind } from "./api";

type Tap = Report["taps"][number];

/** The taps that count: an undo takes back the one before it (the same rule as the server's). */
export function standing(taps: Tap[]): Tap[] {
  const out: Tap[] = [];
  for (const t of taps) {
    if (t.kind === "undo") out.pop();
    else out.push(t);
  }
  return out;
}

export function phoneState(taps: Tap[]) {
  const live = standing(taps);
  const last = (...kinds: TapKind[]) => [...live].reverse().find((t) => kinds.includes(t.kind));
  const stop = last("stopped", "running");
  const cable = last("cable_out", "cable_in", "cable_skip");
  return {
    stopped: stop?.kind === "stopped",
    start: last("counter_start")?.value ?? null,
    end: last("counter_end")?.value ?? null,
    cable: cable?.kind === "cable_out" ? ("out" as const) : cable?.kind === "cable_in" ? ("done" as const)
      : cable ? ("skipped" as const) : ("not_yet" as const),
    cableSince: cable?.kind === "cable_out" ? cable.at : null,
  };
}

export const TONE = { pass: "success", fail: "danger", cannot_say: "accent", not_tried: "neutral" } as const;

export function figure(value: number | null | undefined, locale: string): string {
  return value == null ? "-" : new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(value);
}

/** A time that still means something on paper sent elsewhere: with the date and the zone. */
export function when(iso: string, locale: string, zone?: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short", timeZone: zone }).format(new Date(iso));
}

export function clockTime(iso: string, locale: string, zone?: string): string {
  return new Intl.DateTimeFormat(locale, { timeStyle: "medium", timeZone: zone }).format(new Date(iso));
}

export const counterValue = (text: string): number | null => (/^\d{1,15}$/.test(text.trim()) ? Number(text.trim()) : null);
