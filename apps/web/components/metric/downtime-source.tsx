"use client";
/** Brief 357: under a downtime number, the record it was counted from. When the other record has a different total,
 *  one line says by how much and opens the stops that are in only one. The two are never added. */
import dynamic from "next/dynamic";
import { useState } from "react";
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import { useT } from "@/lib/i18n/use-locale";
import { minutesText } from "@/features/metric-source/format";

export type Downtime = Omit<components["schemas"]["DowntimeOut"], "mttr_minutes" | "stopped_minutes"> & {
  stopped_minutes?: number;
};
type Detail = components["schemas"]["DowntimeDetailOut"];
const SourceNote = dynamic(() => import("@/features/data-source/source-note"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

/** `sourceLine`: the line whose stops and counts these are, on a page that gives no `lineId` for the comparison; null on a
 *  page that says it for all its numbers itself. */
export function DowntimeSource({ down, lineId, sourceLine = lineId }: { down?: Downtime | null; lineId?: string; sourceLine?: string | null }) {
  const { t, locale } = useT();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [failed, setFailed] = useState(false);
  if (!down) return null;
  const diff = down.difference_minutes ?? 0;
  const load = async () => {
    if (detail || !lineId || !API_CONFIGURED) return;
    setFailed(false);
    try {
      setDetail(await api.get<Detail>(`/lines/${encodeURIComponent(lineId)}/downtime`, { query: { start: down.start, end: down.end } }));
    } catch {
      setFailed(true);
    }
  };
  const when = (iso: string) => new Date(iso).toLocaleString(locale === "es" ? "es" : "en-US", { dateStyle: "medium", timeStyle: "short" });
  const rows = (title: string, stops: Detail["only_here"]) => stops.length === 0 ? null : (
    <div className="mt-2">
      <p className="font-medium text-ink">{title}</p>
      <ul>
        {stops.map((s) => (
          <li key={s.id} className="break-words">{s.machine_name ?? t("downtime.no_machine")} · {when(s.start)} · {minutesText(s.minutes)}{s.reason ? ` · ${s.reason}` : ""}</li>
        ))}
      </ul>
    </div>
  );
  return (
    <div className="text-xs text-ink-muted" data-downtime-source={down.source}>
      {sourceLine && down.start && down.end && <SourceNote lineId={sourceLine} from={down.start} to={down.end} />}
      <p>{t(`downtime.from_${down.source}`)}{down.log_from ? ` ${t("downtime.log_from", { when: when(down.log_from) })}` : ""}</p>
      {down.other && diff !== 0 && !lineId && (
        <p>{t(diff > 0 ? `downtime.more_${down.other.source}` : `downtime.less_${down.other.source}`, { diff: minutesText(Math.abs(diff)) })}</p>
      )}
      {down.other && diff !== 0 && lineId && (
        <details onToggle={(e) => { if (e.currentTarget.open) void load(); }}>
          <summary className="cursor-pointer py-1">
            {t(diff > 0 ? `downtime.more_${down.other.source}` : `downtime.less_${down.other.source}`, { diff: minutesText(Math.abs(diff)) })}{" "}
            <span className="text-accent underline">{t("downtime.see_only")}</span>
          </summary>
          {failed && <p role="alert">{t("downtime.failed")}</p>}
          {!detail && !failed && API_CONFIGURED && lineId && <p>{t("downtime.loading")}</p>}
          {detail && (
            <>
              {rows(t(`downtime.only_${down.source}`), detail.only_here)}
              {rows(t(`downtime.only_${down.other.source}`), detail.only_there)}
              {detail.only_here.length + detail.only_there.length === 0 && <p>{t("downtime.same_stops")}</p>}
            </>
          )}
        </details>
      )}
    </div>
  );
}
