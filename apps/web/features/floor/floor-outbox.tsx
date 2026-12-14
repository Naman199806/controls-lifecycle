"use client";
/** The offline outbox as React state (brief 205): saved on the device, sent when the phone is back online. */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ME, readAllTickets, useTickets } from "../tickets/store";
import { drain, OUTBOX_KEY, parseOutbox, resolveField, type OutboxItem } from "./outbox";

interface Outbox { items: OutboxItem[]; add(x: OutboxItem): void; flush(): Promise<void>; online: boolean }
const Ctx = createContext<Outbox | null>(null);

const read = () => { try { return parseOutbox(window.localStorage.getItem(OUTBOX_KEY)); } catch { return []; } };
const write = (q: OutboxItem[]) => { try { window.localStorage.setItem(OUTBOX_KEY, JSON.stringify(q)); } catch { /* full: stays in memory */ } };

export function FloorOutboxProvider({ children }: { children: ReactNode }) {
  const { create, act } = useTickets();
  const [items, setItems] = useState<OutboxItem[]>([]);
  const [online, setOnline] = useState(true);
  const ref = useRef<OutboxItem[]>([]);
  const busy = useRef(false);
  const api = useRef({ create, act });
  useEffect(() => { api.current = { create, act }; }, [create, act]);

  const commit = useCallback((q: OutboxItem[]) => { ref.current = q; setItems(q); write(q); }, []);

  const flush = useCallback(async () => {
    if (busy.current || !ref.current.length || navigator.onLine === false) return;
    busy.current = true;
    const snapshot = ref.current;
    try {
      const { left } = await drain(snapshot, (x) => {
        const { create, act } = api.current;
        if (x.kind === "ticket") {
          create({ title: x.title, description: x.description, kind: x.ticket_kind, priority: x.priority, owner: ME, assignees: [ME],
            machine_id: x.machine_id, machine_name: x.machine_name, line_id: x.line_id, line_name: x.line_name,
            attachments: x.photo ? [x.photo] : [], source: { kind: "manual", id: null, label: "Floor phone", href: "/floor" } });
        } else if (x.kind === "comment") {
          const r = act([x.ticketId], { kind: "comment", text: x.text, attachments: x.photo ? [x.photo] : undefined });
          if (r.skipped.length) throw new Error(r.skipped[0].message);
        } else {
          const t = readAllTickets().find((y) => y.id === x.ticketId);
          if (!t) return;                                              // ticket is gone: nothing to change
          const d = resolveField({ field: x.field, localValue: x.value, localAt: x.at, current: String((t as unknown as Record<string, unknown>)[x.field] ?? ""), remoteAt: t.updated_at });
          if (d.apply) act([x.ticketId], x.field === "priority" ? { kind: "priority", to: x.value as never } : { kind: x.field, to: x.value });
          if (d.note) act([x.ticketId], { kind: "note", text: d.note });
        }
      });
      commit([...left, ...ref.current.filter((y) => !snapshot.includes(y))]);   // plus anything queued while sending
    } finally { busy.current = false; }
  }, [commit]);

  useEffect(() => {
    // Saved items and connection state are only known after mount.
    /* eslint-disable react-hooks/set-state-in-effect */
    commit(read());
    setOnline(navigator.onLine);
    /* eslint-enable react-hooks/set-state-in-effect */
    const up = () => { setOnline(true); void flush(); };
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    const timer = window.setInterval(() => void flush(), 15000);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); window.clearInterval(timer); };
  }, [commit, flush]);
  useEffect(() => { if (items.length) void flush(); }, [items.length, online, flush]);

  const add = useCallback((x: OutboxItem) => commit([...ref.current, x]), [commit]);
  return <Ctx.Provider value={{ items, add, flush, online }}>{children}</Ctx.Provider>;
}

export function useOutbox(): Outbox {
  const v = useContext(Ctx);
  if (!v) throw new Error("useOutbox outside FloorOutboxProvider");
  return v;
}
