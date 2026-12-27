"use client";
/** Numbers per area on the KPI page (brief 346): the server's table, in flow order, adding up to the whole line.
 *  Never sorted or ranked: it says where a line's time goes, not which team is better. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { getAreaNumbers, type LineAreaNumbers } from "./api";
import { useScopeText } from "./area-filter";
import { NONE, type AreaScope } from "./logic";

type Row = NonNullable<LineAreaNumbers["areas"]>[number];

export function AreaNumbers({ lineId, days, scope }: { lineId: string; days: number; scope: AreaScope | null }) {
  const { t } = useT();
  const text = useScopeText();
  const got = useLoad(() => getAreaNumbers(lineId, days), [lineId, days]);
  if (got.error != null) return <ErrorNotice error={got.error} />;
  const data = got.data;
  if (!data?.offered || !data.line) return null;
  const total = data.line.machines;
  const name = (r: Row) => t("area.scope", { area: r.area_id === NONE ? t("area.none") : r.name, n: r.machines, total });
  const min = (seconds: number) => t("area.minutes", { n: Math.round(seconds / 6) / 10 });
  const mttr = (r: Row) => (r.mttr_minutes == null ? "–" : t("area.minutes", { n: r.mttr_minutes }));
  const cols = [t("area.col_downtime"), t("area.col_stops"), t("area.col_mttr"), t("area.col_scrap")];
  const cells = (r: Row) => [min(r.downtime_seconds), String(r.stops), mttr(r), String(r.scrap)];
  const areas = data.areas ?? [];
  const rows = [...areas, { ...data.line, area_id: "", name: "" }];
  const picked = scope && areas.find((r) => r.area_id === scope.id);
  return (
    <div className="space-y-4" data-testid="area-numbers">
      {scope && picked && (
        <Card className="px-4 py-3" data-testid="area-headline">
          <p className="text-sm font-semibold text-ink">{text(scope)}</p>
          <dl className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {cols.map((c, i) => <div key={c}><dt className="text-xs text-ink-muted">{c}</dt><dd className="text-xl font-semibold tabular-nums text-ink">{cells(picked)[i]}</dd></div>)}
          </dl>
          <p className="mt-2 text-sm text-ink-muted">{t("area.no_oee")}</p>
        </Card>
      )}
      <Card>
        <CardHeader title={t("area.numbers_title")} subtitle={t("area.numbers_sub", { days: data.days })} />
        {data.line_source === "work_orders" && <p className="px-4 py-2 text-sm text-ink" data-testid="view-empty">{t("downtime.view_empty_orders")}</p>}
        <ul className="divide-y divide-line">
          {rows.map((r) => (
            <li key={r.area_id || "line"} aria-current={scope?.id === r.area_id ? "true" : undefined}
              className={`px-4 py-2 text-sm ${scope?.id === r.area_id ? "bg-accent-soft" : ""} ${r.area_id ? "" : "font-semibold"}`}>
              <p className="text-ink">{r.area_id ? name(r) : t("area.scope", { area: t("area.whole"), n: total, total })}</p>
              <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-4">
                {cols.map((c, i) => <div key={c}><dt className="text-xs font-normal text-ink-muted">{c}</dt><dd className="tabular-nums text-ink">{cells(r)[i]}</dd></div>)}
              </dl>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
