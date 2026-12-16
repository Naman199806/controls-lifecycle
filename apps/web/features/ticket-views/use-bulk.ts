"use client";
/** Runs one bulk action and remembers how to undo it: the server's batch when signed in, the pure plan in the demo. */
import { useEffect, useRef, useState } from "react";
import { addTicketToProject } from "@/features/projects/board-store";
import { changeFor, undoPlan, type BulkAction } from "../tickets/bulk";
import { applyChange } from "../tickets/logic";
import { reload, SERVER_MODE } from "../tickets/server-store";
import { ME, type TicketApi } from "../tickets/store";
import type { Ticket } from "../tickets/types";
import { runBatch, undoBatch } from "./api";

export interface Done {
  text: string;
  /** Null when there is nothing to undo. */
  undo: (() => Promise<string>) | null;
  /** The demo's project move is undone on the project's own board. */
  project?: { project_id: string; ticket_ids: string[] };
}

const count = (n: number) => `${n} ${n === 1 ? "ticket" : "tickets"}`;
const report = (changed: number, skipped: { message: string }[]) =>
  `Changed ${count(changed)}.${skipped.length ? ` ${skipped.length} left as they were: ${skipped[0].message}` : ""}`;
const why = (e: unknown) => (e instanceof Error ? e.message : "That did not work.");

export function useBulk(tickets: Ticket[], act: TicketApi["act"]) {
  const [done, setDone] = useState<Done | null>(null);
  // Undo must see the tickets as they are when it is pressed, not as they were when the batch ran.
  const latest = useRef(tickets);
  useEffect(() => { latest.current = tickets; }, [tickets]);

  async function run(a: BulkAction, ids: string[]) {
    try {
      if (SERVER_MODE) {
        const r = await runBatch(a, ids, ME.name);
        await reload(ME);
        setDone({ text: report(r.changed, r.skipped), undo: r.changed ? async () => {
          const u = await undoBatch(r.batch_id, ME.name);
          await reload(ME);
          return `Undone on ${count(u.changed)}.${u.skipped.length ? ` ${u.skipped[0].message}` : ""}`;
        } : null });
        return;
      }
      const before = tickets.filter((t) => ids.includes(t.id));
      if (a.action === "project") {
        for (const t of before) await addTicketToProject(a.project_id, a.title, { id: t.id, title: t.title, owner: t.owner.name, team: t.team, kind: t.kind, priority: t.priority, line_id: t.line_id, machine_id: t.machine_id, due_on: t.due_on });
        setDone({ text: `Moved ${count(before.length)} to ${a.title}.`, undo: null, project: { project_id: a.project_id, ticket_ids: ids } });
        return;
      }
      const skipped: { message: string }[] = [];
      const made: Ticket[] = [];
      for (const t of before) {
        const change = changeFor(a, t);
        if (!change) continue;
        const r = act([t.id], change);
        if (r.skipped.length) skipped.push(...r.skipped);
        else made.push(applyChange(t, change, ME, new Date().toISOString(), `bulk-${t.id}`));
      }
      setDone({ text: report(made.length, skipped), undo: made.length ? async () => {
        const plan = undoPlan(a, before, made, latest.current);
        let changed = 0;
        for (const u of plan.changes) if (!act([u.id], u.change).skipped.length) changed++;
        return `Undone on ${count(changed)}.${plan.skipped.length ? ` ${plan.skipped[0].message}` : ""}`;
      } : null });
    } catch (e) {
      setDone({ text: why(e), undo: null });
    }
  }
  const undo = async () => {
    if (!done?.undo) return;
    const fn = done.undo;
    setDone({ text: "Undoing…", undo: null });
    try { setDone({ text: await fn(), undo: null }); } catch (e) { setDone({ text: why(e), undo: null }); }
  };
  return { done, run, undo, clear: () => setDone(null), setDone };
}
