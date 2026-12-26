"use client";
/** "My area" on My overview (brief 346): only the filter a person starts with. Nothing on a company with no areas. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { getMyAreas, setMyArea, type MyAreaLine } from "./api";
import { NONE } from "./logic";

export function MyAreaCard() {
  const { t } = useT();
  const got = useLoad(() => getMyAreas().catch(() => []), []);
  const [saved, setSaved] = useState<MyAreaLine[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const lines = saved ?? got.data ?? [];
  if (!lines.length) return null;
  async function pick(lineId: string, areaId: string | null) {
    setError(null);
    try { setSaved(await setMyArea(lineId, areaId)); } catch (e) { setError(e); }
  }
  return (
    <Card data-testid="me-area">
      <CardHeader title={t("area.my_title")} subtitle={t("area.my_sub")} />
      <div className="space-y-3 px-4 py-3 text-sm">
        {lines.map((l) => (
          <label key={l.line_id} className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-ink">{t("area.my_for", { line: l.line_name })}</span>
            <Select aria-label={t("area.my_for", { line: l.line_name })} className="h-11 sm:w-72" value={l.my_area ?? ""} onChange={(e) => void pick(l.line_id, e.target.value || null)}>
              <option value="">{t("area.whole")}</option>
              {l.areas.map((a) => <option key={a.id} value={a.id}>{t("area.scope", { area: a.name, n: a.machine_ids.length, total: l.total })}</option>)}
              <option value={NONE}>{t("area.none")}</option>
            </Select>
          </label>
        ))}
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}
