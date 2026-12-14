"use client";
/** Shift board, line book list and the machine's tickets for the floor app (brief 205). All read from the saved copies, so they open offline. */
import { useMemo, useState } from "react";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ME, useTickets } from "../tickets/store";
import { useOutbox } from "./floor-outbox";
import { recentCards } from "./idb";
import { BigButton, Section } from "./ui";

const field = "min-h-12 w-full rounded-lg border-2 border-ink/60 bg-surface px-3 text-base text-ink focus:border-accent focus:outline-none";

export function ShiftBoard() {
  const { tickets, ready } = useTickets();
  const groups = useMemo(() => {
    const open = tickets.filter((t) => t.status !== "done" && t.status !== "verified" && !t.restricted);
    const by = new Map<string, typeof open>();
    for (const t of open) by.set(t.team || "No team", [...(by.get(t.team || "No team") ?? []), t]);
    return [...by.entries()];
  }, [tickets]);
  if (!ready) return <Skeleton className="h-28 w-full" />;
  return (
    <div className="space-y-3" data-testid="floor-board">
      <h1 className="text-xl font-bold">Shift board</h1>
      {groups.length === 0 && <p className="text-base text-ink-muted">Nothing open.</p>}
      {groups.map(([team, ts]) => (
        <Section key={team} title={team} count={ts.length}>
          <ul className="divide-y divide-line">{ts.map((t) => <li key={t.id} className="py-2 text-base"><span className="font-semibold">{t.title}</span> <span className="text-ink-muted">· {t.machine_name ?? t.line_name ?? "no machine"} · {t.priority} · {t.assignees[0]?.name ?? "not taken"}</span></li>)}</ul>
        </Section>
      ))}
    </div>
  );
}

export function LineBookList({ open }: { open: (machineId: string) => void }) {
  const cards = useLoad(() => recentCards(), []);
  return (
    <div className="space-y-3" data-testid="floor-book">
      <h1 className="text-xl font-bold">Line book for this machine</h1>
      <p className="text-base text-ink-muted">Pick a machine you scanned today. Its line book pages are saved on this phone.</p>
      {cards.data == null ? <Skeleton className="h-12 w-full" /> : cards.data.length === 0 ? <p className="text-base">Scan a machine first.</p> : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {cards.data.map(({ card }) => (
            <li key={card.machine.id}>
              <button type="button" onClick={() => open(card.machine.id)} className="flex min-h-14 w-full flex-col items-start justify-center rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-left">
                <span className="text-base font-semibold">{card.machine.name}</span>
                <span className="text-sm text-ink-muted">{card.line_main?.length ? `${card.line_main.length} line book page(s)` : "No line book pages saved"}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Open tickets on a scanned machine: Take, Comment, New ticket. Take and Comment go through the outbox. */
export function MachineTickets({ machineId, onNew }: { machineId: string; onNew: () => void }) {
  const { tickets } = useTickets();
  const { add } = useOutbox();
  const [text, setText] = useState<Record<string, string>>({});
  const mine = tickets.filter((t) => t.machine_id === machineId && t.status !== "done" && t.status !== "verified");
  const { act } = useTickets();
  return (
    <Section title="Tickets on this machine" count={mine.length}>
      <ul className="space-y-3" data-testid="machine-tickets">
        {mine.map((t) => (
          <li key={t.id} className="space-y-2">
            <p className="text-base font-semibold">{t.title} <span className="font-normal text-ink-muted">· {t.status.replace("_", " ")} · {t.assignees[0]?.name ?? "not taken"}</span></p>
            <div className="flex flex-wrap gap-2">
              {!t.assignees.some((a) => a.id === ME.id) && <BigButton onClick={() => act([t.id], { kind: "assign", to: ME })}>Take</BigButton>}
              <input aria-label={`Comment on ${t.title}`} value={text[t.id] ?? ""} onChange={(e) => setText({ ...text, [t.id]: e.target.value })} className={field + " flex-1"} placeholder="Comment" />
              <BigButton disabled={!(text[t.id] ?? "").trim()} onClick={() => { add({ kind: "comment", id: `${Date.now()}-${t.id}`, at: new Date().toISOString(), ticketId: t.id, text: text[t.id].trim(), photo: null }); setText({ ...text, [t.id]: "" }); }}>Send comment</BigButton>
            </div>
          </li>
        ))}
        {mine.length === 0 && <li className="text-base text-ink-muted">No open tickets here.</li>}
      </ul>
      <BigButton tone="primary" onClick={onNew} className="mt-3 w-full min-h-14">New ticket</BigButton>
    </Section>
  );
}
