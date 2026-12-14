"use client";
/**
 * Brief 195: the store moved to features/tickets/store.ts. `useOrders().create` keeps the old work-order shape (the fix
 * check's "Act on this" uses it): the person it is given to becomes the assignee, and the owner is that person too, else you.
 */
import { useCallback } from "react";
import type { Priority } from "../tickets/types";
import { MANUAL_SOURCE, type Prefill } from "../tickets/logic";
import { ME, useTickets, type TicketApi } from "../tickets/store";
import type { Person, Ticket } from "../tickets/types";

export { ME, useMe, usePeople, usePlaces, useToday } from "../tickets/store";

export interface NewOrder {
  title: string; machine_id: string | null; machine_name: string | null; line_id: string | null; line_name: string | null;
  priority: Priority; assignee: Person | null; due_on: string | null; prefill: Pick<Prefill, "source" | "fault_code" | "stop_minutes" | "cause" | "cause_source">;
  note?: string;
}

export interface OrderApi extends Omit<TicketApi, "create"> { create: (o: NewOrder) => Ticket | Promise<Ticket> }

export function useOrders(): OrderApi {
  const api = useTickets();
  const { create: createTicket } = api;
  const create = useCallback((n: NewOrder) => createTicket({
    title: n.title, kind: "work_order", priority: n.priority, owner: n.assignee ?? ME, assignees: n.assignee ? [n.assignee] : [], due_on: n.due_on,
    machine_id: n.machine_id, machine_name: n.machine_name, line_id: n.line_id, line_name: n.line_name,
    source: n.prefill.source ?? MANUAL_SOURCE, fault_code: n.prefill.fault_code, stop_minutes: n.prefill.stop_minutes, cause: n.prefill.cause, cause_source: n.prefill.cause_source,
    note: n.note,
  }), [createTicket]);
  return { ...api, create };
}
