"use client";
/** On the line page (brief 289): handovers signed and not yet acknowledged, with how long they have waited.
 *  Past 30 minutes it turns into a warning. Renders nothing when none are waiting. */
import Link from "next/link";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { waitingHandovers } from "./api";
import { waitingText } from "./logic";

export function HandoverWaitingBanner({ lineId }: { lineId: string }) {
  const { t } = useT();
  const w = useLoad(() => waitingHandovers(lineId).catch(() => []), [lineId]);
  const list = w.data ?? [];
  if (list.length === 0) return null;
  return (
    <div role="status" className="mb-3 space-y-1">
      {list.map((x) => (
        <p key={x.id} className={`rounded-md border px-3 py-2 text-sm text-ink ${x.overdue ? "border-danger bg-danger-soft" : "border-accent bg-accent-soft"}`}>
          <Link className="font-medium underline" href={x.href}>{t("handover.banner_link", { shift: x.shift_name })}</Link>{t("handover.banner_rest", { name: x.signed_name ?? "", waiting: waitingText(x, t) })}
        </p>
      ))}
    </div>
  );
}
