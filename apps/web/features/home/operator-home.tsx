"use client";
/**
 * Home for an operator (brief 330): their line, what is stopped right now, and the latest handover. Reads only;
 * nothing here writes to a plant system.
 */
import { useEffect, useState } from "react";
import { Badge, ButtonLink, Card, CardHeader } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { listHandovers } from "@/features/handover/api";
import { statusText } from "@/features/handover/logic";
import type { Handover } from "@/features/handover/types";
import { getLineLive } from "@/features/live/api";
import { loadAllLines } from "@/features/personas/all-lines";
import { stoppedNow } from "@/features/personas/jobs";
import { intlTag } from "@/lib/i18n/locale";
import { useT } from "@/lib/i18n/use-locale";

type Live = Awaited<ReturnType<typeof getLineLive>>;

/** undefined: still loading; null: could not be read (said on screen, never shown as "nothing"). */
interface Data { name: string; live?: Live | null; handover?: Handover | "none" | null }

const REFRESH_MS = 30_000;

export function OperatorHome({ lineId }: { lineId: string | null }) {
  const { t, locale } = useT();
  const time = (iso: string) => new Date(iso).toLocaleTimeString(intlTag(locale), { hour: "2-digit", minute: "2-digit" });
  const [data, setData] = useState<Data | null>(null);

  useEffect(() => {
    if (!lineId) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      const name = (await loadAllLines().catch(() => [])).find((l) => l.id === lineId)?.name ?? "";
      const [status, handover] = await Promise.all([
        getLineLive(lineId, name).catch(() => null),
        listHandovers(lineId).then((p): Handover | "none" => p.items[0] ?? "none", () => null),
      ]);
      if (!live) return;
      setData({ name, live: status, handover });
      timer = setTimeout(load, REFRESH_MS);
    };
    void load();
    return () => { live = false; clearTimeout(timer); };
  }, [lineId]);

  if (!lineId) {
    return (
      <Card className="mx-auto max-w-2xl px-4 py-4" data-testid="operator-home">
        <h1 className="text-lg font-semibold text-ink">{t("home.op_no_line")}</h1>
        <p className="mt-1 text-sm text-ink-muted">{t("home.op_no_line_body")}</p>
      </Card>
    );
  }
  if (!data) return <PageSkeleton shape="cards" label={t("home.op_opening")} heading />;

  const stopped = stoppedNow(data.live?.machines ?? []);
  const read = data.live?.machines.some((m) => !m.stale && m.state !== "unknown") ?? false;
  const h = data.handover;

  return (
    <div className="mx-auto max-w-2xl space-y-4" data-testid="operator-home">
      <h1 className="text-xl font-semibold tracking-tight text-ink">{data.name || t("home.op_your_line")}</h1>

      <Card aria-label={t("home.op_stop")} data-testid="current-stop">
        <CardHeader title={t("home.op_stop")} />
        {stopped.length > 0 ? (
          <ul className="divide-y divide-line">
            {stopped.map((s) => (
              <li key={s.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2 text-base text-ink">
                <span><span className="font-semibold">{s.name}</span>: {s.reason === "No reason given" ? t("home.op_no_reason") : s.reason}</span>
                {s.since && <span className="text-sm text-ink-muted">{t("home.op_since", { time: time(s.since) })}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-4 py-3 text-sm text-ink-muted">
            {t(data.live === null ? "home.op_unread" : read ? "home.op_none_stopped" : "home.op_no_data")}
          </p>
        )}
        <div className="border-t border-line px-4 py-3">
          <ButtonLink href="/floor/stops" variant="primary" className="min-h-11">{t("home.op_give_reason")}</ButtonLink>
        </div>
      </Card>

      <Card aria-label={t("home.op_handover")} data-testid="handover-summary">
        <CardHeader title={t("home.op_handover")}
          actions={h && h !== "none" ? <Badge tone={h.status === "acknowledged" ? "success" : "accent"}>{statusText(h.status, t)}</Badge> : undefined} />
        <p className="px-4 py-3 text-base text-ink">
          {h === null ? t("home.op_handover_unread") : h === "none" || !h ? t("home.op_no_handover") : h.summary}
        </p>
        <div className="border-t border-line px-4 py-3">
          <ButtonLink href={`/lines/${encodeURIComponent(lineId)}/shift`} className="min-h-11">{t("home.op_open_handover")}</ButtonLink>
        </div>
      </Card>
    </div>
  );
}
