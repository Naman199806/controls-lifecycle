"use client";
/** Open temporary repairs on the machine's card and the line's page (brief 359). Nothing open: nothing is drawn. */
import Link from "next/link";
import { API_CONFIGURED } from "@/lib/api";
import { useT } from "@/lib/i18n/use-locale";
import { useLoad } from "../plants/use-load";
import { useSnapshot } from "../offline/use-snapshot";
import { getOpenRepairs } from "./api";
import { CloseRepair } from "./close-form";
import { carriedText, named } from "./logic";

export function TemporaryRepairs({ lineId, machineId, compact = false }: { lineId?: string; machineId?: string; compact?: boolean }) {
  const { t, locale } = useT();
  const got = useLoad(() => getOpenRepairs(machineId ? { machineId } : { lineId: lineId! }), [lineId, machineId]);
  const items = useSnapshot(`temporary:${machineId ?? lineId}`, got.data).data;
  if (!items?.length) return null;
  return (
    <section aria-label={t("carry.temporary_title")} data-testid="temporary-repairs"
      className={compact ? "border-t border-line py-2" : "mb-5 rounded-lg border border-line bg-surface shadow-card"}>
      <h3 className={compact ? "font-semibold text-ink" : "border-b border-line px-4 py-3 text-sm font-semibold text-ink"}>
        {t("carry.temporary_title")}{!API_CONFIGURED && <span className="font-normal text-ink-muted"> · {t("carry.sample")}</span>}
      </h3>
      <ul className="divide-y divide-line">
        {items.map((r) => (
          <li key={r.id} className={compact ? "space-y-1 py-2" : "space-y-2 px-4 py-3 text-sm"}>
            <Link className="block font-medium underline" href={r.href}>{compact ? r.what : named({ machine_name: r.machine_name, text: r.what })}</Link>
            {r.carried && <p className="text-ink-muted">{carriedText(r.carried, t, locale)}</p>}
            <CloseRepair repairId={r.id} onClosed={got.reload} />
          </li>
        ))}
      </ul>
    </section>
  );
}
