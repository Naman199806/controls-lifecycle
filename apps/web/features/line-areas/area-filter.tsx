"use client";
/** The area picker on a line's pages, and the strip that says a filter is on (brief 346). Renders nothing on a line
 *  with no approved areas or 12 machines or fewer. */
import { Button, Select } from "@/components/ui/primitives";
import { intlTag } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";
import { NONE, sinceDay, type AreaScope } from "./logic";
import type { LineArea } from "./use-line-area";

/** "Packing, 12 of 60 machines": goes with every count of a filtered page. */
export function useScopeText(): (scope: AreaScope) => string {
  const { t } = useT();
  return (scope) => t("area.scope", { area: scope.name || t("area.none"), n: scope.count, total: scope.total });
}

export function AreaFilter({ state, className }: { state: LineArea; className?: string }) {
  const { t, locale } = useT();
  const text = useScopeText();
  const { data, scope, pick } = state;
  if (!data.offered) return null;
  return (
    <div className={`mb-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-3 ${className ?? ""}`} data-testid="area-filter">
      <label className="flex items-center gap-2 text-sm text-ink-muted">
        <span>{t("area.label")}</span>
        <Select aria-label={t("area.label")} className="h-11 w-56 md:h-9" value={scope?.id ?? ""} onChange={(e) => pick(e.target.value || null)}>
          <option value="">{t("area.whole")}</option>
          {data.areas.map((a) => <option key={a.id} value={a.id}>{t("area.scope", { area: a.name, n: a.machine_ids.length, total: data.total })}</option>)}
          <option value={NONE}>{t("area.scope", { area: t("area.none"), n: data.not_in_area.length, total: data.total })}</option>
        </Select>
      </label>
      {scope && (
        <div role="status" data-testid="area-on" className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1 rounded-md border-2 border-accent bg-accent-soft px-3 py-1.5 text-sm text-ink">
          <span className="font-semibold">{t("area.showing", { scope: text(scope) })}</span>
          {data.since && <span className="text-ink-muted">{t("area.since", { day: sinceDay(data.since, intlTag(locale)) })}</span>}
          <Button size="sm" className="ml-auto min-h-11 md:min-h-0" onClick={() => pick(null)}>{t("area.show_whole")}</Button>
        </div>
      )}
    </div>
  );
}
