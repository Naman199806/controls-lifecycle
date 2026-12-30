"use client";
/** What a changeover's times were worked out from (brief 380): the rule and the stored values, and whether the raw
 *  readings around it are still there. */
import { useChangeoverValuesT } from "@/lib/i18n/changeovervalues";
import type { Entry } from "./types";

export function CameFrom({ entry }: { entry: Entry }) {
  const { t, locale } = useChangeoverValuesT();
  if (!entry.rule) return null;                    // floor taps only: nothing was read
  const at = (iso: string) => new Date(iso).toLocaleString(locale === "es" ? "es" : "en-US",
    { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const values = entry.values ?? [];
  return (
    <section aria-label={t("covalues.title")} className="space-y-1">
      {entry.raw_removed && <p data-raw-removed className="text-ink">{t("covalues.removed")}</p>}
      <h4 className="font-medium text-ink">{t("covalues.title")}</h4>
      {values.length === 0 ? <p className="text-ink-muted">{t("covalues.none")}</p> : (
        <ul className="divide-y divide-line">
          {values.map((v) => (
            <li key={`${v.signal}-${v.at}`} className="flex flex-wrap justify-between gap-x-3 py-1">
              <span>{t(v.signal === "product" ? "covalues.product" : "covalues.count", { value: v.value })}</span>
              <span className="tabular-nums text-ink-muted">{at(v.at)}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-ink-muted">{t("covalues.rule", { rule: entry.rule })}</p>
    </section>
  );
}
