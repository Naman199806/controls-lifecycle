"use client";
/** Settings › Notifications (brief 109): my notifications for everyone; company channels and the log for admins. */
import { useEffect, useState } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { listChannels } from "./api";
import { ChannelsPanel } from "./channels-panel";
import { DeliveryLog } from "./delivery-log";
import type { ChannelSettings, SettingsChannel } from "./logic";
import { MyModesPanel } from "./my-modes";
import { MyNotificationsPanel } from "./my-notifications";

export function NotificationsSettings() {
  const { admin } = usePersona();
  const [channels, setChannels] = useState<ChannelSettings[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!admin) return;
    let live = true;
    listChannels().then((c) => { if (live) setChannels(c); }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [admin]);

  const configured = channels ? new Set(channels.filter((c) => c.configured && (c.live ?? c.enabled)).map((c) => c.channel as SettingsChannel)) : null;
  return (
    <div className="space-y-4 md:space-y-5">
      <MyModesPanel />
      <MyNotificationsPanel configured={admin ? configured : null} />
      {admin && (
        <>
          <ChannelsPanel channels={channels} error={error}
            onChange={(c) => setChannels((cur) => (cur ?? []).map((x) => (x.channel === c.channel ? c : x)))} />
          <DeliveryLog />
        </>
      )}
    </div>
  );
}
