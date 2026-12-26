"use client";
/** One area of a shift handover (brief 346): the server's numbers and facts for that area. Output and OEE are the
 *  whole line's, so they are not shown here. Signing stays on the whole handover. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { getShiftArea } from "./api";
import { useScopeText } from "./area-filter";
import type { AreaScope } from "./logic";

export function ShiftAreaView({ reportId, scope }: { reportId: string; scope: AreaScope }) {
  const { t } = useT();
  const text = useScopeText();
  const got = useLoad(() => getShiftArea(reportId, scope.id), [reportId, scope.id]);
  if (got.error != null) return <ErrorNotice error={got.error} />;
  if (!got.data) return <SkeletonRows rows={6} />;
  const v = got.data;
  const numbers: [string, string][] = [
    [t("area.col_downtime"), t("area.minutes", { n: Math.round(v.downtime_seconds / 60) })],
    [t("area.col_stops"), String(v.stops)],
    [t("area.col_mttr"), v.mttr_minutes == null ? "–" : t("area.minutes", { n: v.mttr_minutes })],
    [t("area.col_scrap"), String(v.scrap)],
  ];
  return (
    <div className="space-y-4" data-testid="shift-area">
      <p className="text-sm text-ink-muted">{t("area.shift_note")}</p>
      <Card>
        <CardHeader title={text(scope)} />
        <dl className="grid grid-cols-2 gap-3 px-4 py-3 sm:grid-cols-4">
          {numbers.map(([k, n]) => <div key={k}><dt className="text-xs text-ink-muted">{k}</dt><dd className="text-xl font-semibold tabular-nums text-ink">{n}</dd></div>)}
        </dl>
        <p className="px-4 pb-3 text-sm text-ink-muted">{t("area.no_oee")}</p>
      </Card>
      {v.sections.filter((s) => s.facts.length > 0).map((s) => (
        <Card key={s.key}>
          <CardHeader title={s.title} />
          <ul className="divide-y divide-line">
            {s.facts.map((f) => (
              <li key={f.id} className="px-4 py-2 text-sm text-ink">{f.href ? <Link href={f.href} className="hover:underline">{f.text}</Link> : f.text}</li>
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}
