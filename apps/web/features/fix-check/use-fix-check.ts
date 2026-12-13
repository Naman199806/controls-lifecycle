"use client";
import { listIncidents } from "@/features/incidents/api";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import type { Order } from "@/features/work-orders/orders-types";
import { checkFix } from "./check";
import { toStopEvents } from "./events";
import { demoStopEvents } from "./demo";
import { doneAt } from "./fixes";

/** The stop log for one machine (failure work orders + logged stops). Read-only. */
export function useStopEvents(machineId: string | null) {
  return useLoad(async () => {
    if (!machineId) return [];
    const [wos, inc] = await Promise.all([listMachineWorkOrders(machineId).catch(() => []), listIncidents({ machineId }).then((p) => p.items).catch(() => [])]);
    return [...toStopEvents(wos, inc), ...(API_CONFIGURED ? [] : demoStopEvents(machineId, new Date()))];
  }, [machineId]);
}

/** The before/after result for one fix; null while it is not done or while the log loads. */
export function useFixResult(o: Order, today: string) {
  const events = useStopEvents(doneAt(o) ? o.machine_id : null);
  const at = doneAt(o);
  if (!at || !today || !events.data || !o.fault_code) return { result: null, loading: !!at && !events.data && events.error == null, error: events.error };
  return { result: checkFix({ fault: o.fault_code, doneAt: at, now: today, events: events.data }), loading: false, error: null };
}
