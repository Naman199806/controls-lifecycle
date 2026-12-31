"use client";
/** Columns that could be read both ways, said in words with a switch (brief 394). Nothing is guessed in silence. */
import { Button } from "@/components/ui/primitives";
import { useReadingT } from "@/lib/i18n/reading";
import { dateWords, numberWords } from "./words";

export interface Reading { column: string; kind: "number" | "date"; chosen: string; example: string; value: string; other: string }
/** What the switch picks: the other decimal mark or the other date order. */
export interface Switched { decimal?: "." | ","; dateOrder?: "month_first" | "day_first" }

export function switched(r: Reading): Switched {
  return r.kind === "number" ? { decimal: r.chosen === "." ? "," : "." } : { dateOrder: r.chosen === "day_first" ? "month_first" : "day_first" };
}

export function ReadingNotes({ readings, onSwitch, disabled }: { readings?: Reading[]; onSwitch?: (s: Switched) => void; disabled?: boolean }) {
  const { t, locale } = useReadingT();
  if (!readings?.length) return null;
  const say = (r: Reading, v: string) => (r.kind === "number" ? numberWords(v, locale) : dateWords(v, locale));
  return (
    <div role="group" aria-label={t("reading.title")} data-testid="reading-notes" className="rounded-md border border-line-strong bg-surface-sunken px-3 py-2">
      <p className="text-sm font-semibold text-ink">{t("reading.title")}</p>
      <ul className="mt-1 space-y-2">
        {readings.map((r) => (
          <li key={`${r.column}-${r.kind}`} className="flex flex-wrap items-center justify-between gap-2 text-sm text-ink">
            <span className="min-w-0 break-words">{t(`reading.${r.kind}`, { column: r.column, example: r.example, value: say(r, r.value) })}</span>
            {onSwitch && <Button disabled={disabled} onClick={() => onSwitch(switched(r))}>{t("reading.switch", { other: say(r, r.other) })}</Button>}
          </li>
        ))}
      </ul>
    </div>
  );
}
