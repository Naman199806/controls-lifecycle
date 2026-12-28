"use client";
/** The warning above numbers whose times a wrong clock touches, or that a correction moved (brief 366). Nothing
 *  otherwise. */
import Link from "next/link";
import { useConnectT } from "@/lib/i18n/connect";
import { dateTime } from "./date";
import { warning } from "./logic";
import { useClocks } from "./use-clocks";

export function ClockNote({ lineId, machineId, compact = false }: { lineId?: string; machineId?: string; compact?: boolean }) {
  const { t, locale } = useConnectT();
  const { clocks } = useClocks({ lineId, machineId });
  const shown = clocks.map((c) => ({ c, lines: warning(c, t, (iso) => dateTime(iso, locale)) })).filter((x) => x.lines.length);
  if (!shown.length) return null;
  return (
    <div role="status" data-testid="clock-note" className={`rounded-md border border-accent bg-accent-soft px-3 py-2 text-ink ${compact ? "mb-2 text-xs" : "mb-3 text-sm"}`}>
      {shown.map(({ c, lines }) => (
        <div key={c.connection_id} data-clock={c.verdict} className="not-first:mt-2">
          {lines.map((l) => <p key={l} className="break-words">{l}</p>)}
          <Link className="font-medium text-accent-strong underline" href={`/settings/integrations/connections?id=${encodeURIComponent(c.connection_id)}`}>{t("clock.open")}</Link>
        </div>
      ))}
    </div>
  );
}
