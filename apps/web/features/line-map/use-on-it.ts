"use client";
/** Who is on what, for the map, the 3D view and the floor TV (brief 344): read every few seconds, kept when the network
 *  drops, and sending whatever waits on this device. */
import { useCallback, useMemo } from "react";
import { useT } from "@/lib/i18n/use-locale";
import type { Marks } from "../map-overlays/types";
import { useOfflineHandler, useOfflineQueue } from "../offline/device-queue";
import { hhmm } from "../offline/snapshot";
import { useSnapshot } from "../offline/use-snapshot";
import { usePoll } from "../live/use-poll";
import { getLineOnIt, sender } from "./help-api";
import { onItClaims, onItMarks, sendHelp } from "./help-logic";

const ON_IT_POLL_MS = 5_000;

export function useOnIt(lineId: string, marks?: Marks): Marks {
  const { t, locale } = useT();
  const queue = useOfflineQueue();
  const words = useCallback(() => ({ ranAgain: t("fixit.ran_again") }), [t]);
  useOfflineHandler("machine_help", (item) => sendHelp(item, sender, words()));
  const poll = usePoll(() => getLineOnIt(lineId), ON_IT_POLL_MS, [lineId, queue.sentAt]);
  const kept = useSnapshot(`on-it:${lineId}`, poll.data).data;
  return useMemo(
    () => onItMarks(marks, onItClaims(kept ?? [], queue.items), (c) => t("fixit.mark", { name: c.user_name, time: hhmm(c.taken_at) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `t` is new on every render; the words only change with the language
    [marks, kept, queue.items, locale]);
}
