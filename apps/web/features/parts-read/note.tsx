"use client";
/** Beside a number of parts (brief 383): how many of them were made while the line was not read, and that
 *  availability, performance, quality and OEE claim nothing for them. Nothing to say: nothing is shown. */
import { usePartsReadT } from "@/lib/i18n/partsread";
import { cellText, notReadLines, type PartsNotRead } from "./logic";

/** In a table of parts: how many of the number beside it were not read; nothing when none. */
export function NotReadCell({ value }: { value?: PartsNotRead | null }) {
  const { t } = usePartsReadT();
  const text = cellText(value, t);
  return text ? <span className="block text-xs text-ink-muted">{text}</span> : null;
}

export function PartsNotReadNote({ value, counted, rejects = 0, rule = true, className = "" }: {
  value?: PartsNotRead | null; counted: number; rejects?: number; rule?: boolean; className?: string;
}) {
  const { t } = usePartsReadT();
  const lines = notReadLines(value, counted, rejects, t);
  if (!lines.length) return null;
  return (
    <section className={`rounded-lg border border-line bg-surface px-4 py-3 shadow-card ${className}`} data-parts-not-read aria-label={t("partsread.label")}>
      <h2 className="text-sm font-medium text-ink">{t("partsread.title")}</h2>
      {lines.map((l) => <p key={l} className="text-sm tabular-nums text-ink">{l}</p>)}
      {rule && <p className="text-sm text-ink-muted">{t("partsread.rule")}</p>}
    </section>
  );
}
