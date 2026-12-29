/** Which source a line's numbers come from (brief 373): the words for the server's answer. Pure; no rule is decided here. */
import type { Translate } from "@/lib/i18n/locale";

export const SHOWN = 6;

export interface Stretch { source: "live" | "export"; start: string; end: string; chosen?: boolean }
export interface Source {
  source: "live" | "export" | "both" | "none";
  export_present?: boolean;
  stretches: Stretch[];
}

export function headline(s: Source, t: Translate): string | null {
  if (s.source === "none") return null;
  if (s.source === "both") return t("source.both");
  if (s.source === "live" && s.export_present) return t("source.live_over_export");
  return t(`source.${s.source}`);
}

/** The latest stretches, oldest first; none when the source does not change. */
export function changes(s: Source, t: Translate, when: (iso: string) => string): string[] {
  if (s.stretches.length < 2 && !s.stretches.some((x) => x.chosen)) return [];
  return s.stretches.slice(-SHOWN).map((x) =>
    t(x.chosen ? "source.stretch_chosen" : `source.stretch_${x.source}`, { from: when(x.start), to: when(x.end) }));
}
