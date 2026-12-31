"use client";
/** The same live numbers as the line page, for the floor phone (brief 284): one payload, one formula (rules.live_kpi). */
import { useEffect, useState } from "react";
import { getLiveKpis } from "../live/kpi-api";
import { LiveKpiPanel } from "../live/kpi-panel";
import { ActNowPushSettings, useActNowNotify } from "../alerts/act-now-push";
import type { ActNow } from "../live/kpi-types";
import { useMayRead } from "@/features/access/may-read";

export function FloorLiveStrip({ lineId, lineName }: { lineId: string; lineName: string }) {
  const [card, setCard] = useState<ActNow | null>(null);
  const may = useMayRead("/lines/{line_id}/live-kpis");
  useEffect(() => {
    if (!may) return;
    let alive = true;
    const tick = () => getLiveKpis(lineId, lineName).then((k) => alive && setCard(k.act_now)).catch(() => undefined);
    void tick(); const t = setInterval(tick, 10_000);
    return () => { alive = false; clearInterval(t); };
  }, [lineId, lineName, may]);
  useActNowNotify(card);
  return (
    <div className="space-y-3" data-testid="floor-live-strip">
      <LiveKpiPanel lineId={lineId} lineName={lineName} compact />
      <ActNowPushSettings />
    </div>
  );
}
