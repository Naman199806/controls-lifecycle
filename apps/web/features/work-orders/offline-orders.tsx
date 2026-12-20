"use client";
/** The offline part of My work (brief 294), loaded after first paint (next/dynamic) so the queue and its storage stay out of the
 *  first-load JS of every page that lists orders. It keeps the last list on the device, sends queued status updates and shows what waits. */
import { useEffect } from "react";
import { ConflictError, OfflineLine, useOfflineHandler, useSnapshot, WaitingPanel } from "../offline/device";
import type { Ticket } from "../tickets/types";
import type { ActResult } from "../tickets/store";

export interface StatusUpdate { ticketId: string; number: string; baseStatus: string; to: string; wait_reason?: string; close_reason?: string }
export interface Shown<T> { data: T | null; savedAt: string | null }

export default function OfflineOrders({ live, orders, act, describe, statusLabel, onShown }: {
  live: unknown;
  orders: Ticket[];
  act: (id: string, to: string, wait_reason?: string, close_reason?: string) => ActResult;
  describe: (u: StatusUpdate) => string;
  statusLabel: (s: Ticket["status"]) => string;
  onShown: (s: Shown<unknown>) => void;
}) {
  const { data, savedAt } = useSnapshot<unknown>("my-work:orders", live);
  useEffect(() => { onShown({ data, savedAt }); }, [data, savedAt, onShown]);

  // An update made with no signal waits on the device; when it is sent, an order someone else moved on is a conflict, said in words.
  useOfflineHandler("work_order", async (item) => {
    const u = item.payload as StatusUpdate;
    const now = orders.find((o) => o.id === u.ticketId);
    if (!now) throw new ConflictError(`${u.number} is no longer on your list, so your update to "${describe(u)}" was not applied.`);
    if (now.status === u.to && (u.to !== "waiting" || now.wait_reason === u.wait_reason)) return;   // already so: sent before, or someone did the same
    if (now.status !== u.baseStatus) {
      const who = now.status === "done" ? "Someone else closed" : "Someone else changed";
      throw new ConflictError(`${who} ${u.number} while you were offline (it is now "${statusLabel(now.status)}"), so your update to "${describe(u)}" was not applied.`);
    }
    const r = act(u.ticketId, u.to, u.wait_reason, u.close_reason);
    if (r.skipped.length) throw new ConflictError(r.skipped[0].message);
  });

  return <div className="space-y-2 px-4 pt-3 empty:hidden"><OfflineLine savedAt={savedAt} /><WaitingPanel kinds={["work_order"]} /></div>;
}
