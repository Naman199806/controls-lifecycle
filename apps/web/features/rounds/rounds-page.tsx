"use client";
/**
 * /floor/rounds (brief 218): what is due, scan the machine to start, do the round. Once opened with a connection the
 * page, the rounds and the photos stay on the phone; a finished round waits there until it can be sent.
 */
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx, Skeleton } from "@/components/ui/primitives";
import { resolveToken } from "../floor/api";
import { Scanner } from "../floor/scan";
import { BigButton, Section } from "../floor/ui";
import { listPlants } from "../plants/api";
import { useLoad } from "../plants/use-load";
import { ME, useTickets } from "../tickets/store";
import { listRounds } from "./api";
import { coversMachine, dueList, type DueStatus } from "./logic";
import type { MakeTicket } from "./mock";
import { discardRun, useRoundOutbox } from "./outbox";
import { RunView } from "./run-view";
import type { Round } from "./types";

const PLANT_KEY = "racklore.rounds.plant.v1";
const NAME_KEY = "racklore.rounds.name.v1";
const CHIP: Record<DueStatus, [string, string]> = {
  overdue: ["Overdue", "border-danger text-danger"], due: ["Due now", "border-accent text-ink"], unscheduled: ["No schedule", "border-ink/40 text-ink-muted"],
  done: ["Done", "border-success text-success"], late: ["Done late", "border-ink/60 text-ink"], skipped: ["Skipped", "border-danger text-danger"],
};

async function plant(): Promise<string | null> {
  try {
    const id = new URLSearchParams(window.location.search).get("plant") ?? (await listPlants())[0]?.id ?? null;
    if (id) window.localStorage.setItem(PLANT_KEY, id);
    return id;
  } catch (e) {
    const saved = window.localStorage.getItem(PLANT_KEY);
    if (saved) return saved;
    throw e;
  }
}

interface Open { round: Round; scanned: boolean }

export function RoundsPage() {
  const where = useLoad(plant, []);
  const plantId = where.data;
  const { create } = useTickets();
  // Sample build only: with a server, the ticket is made (and routed) there.
  const makeTicket = useCallback<MakeTicket>(async (t) => {
    const made = await create({
      title: t.title, description: t.description, kind: "work_order", priority: "normal", owner: ME, assignees: [ME],
      machine_id: t.machine_id, machine_name: t.machine_name, line_id: t.line_id, line_name: t.line_name,
      source: { kind: "round", id: null, label: `Round: ${t.round_title}`, href: `/lines/${t.line_id}/rounds` },
    });
    return { id: made.id, number: Number(String(made.number).replace(/\D/g, "")) };
  }, [create]);
  const box = useRoundOutbox(plantId ?? null, makeTicket);
  const list = useLoad(async () => (plantId ? listRounds(plantId) : null), [plantId, box.sent]);
  const [team, setTeam] = useState("");
  const [scanFor, setScanFor] = useState<Round | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [online, setOnline] = useState(true);
  const [now, setNow] = useState<Date | null>(null);       // the clock is read after mount: the page is prerendered

  useEffect(() => {
    // Saved name and connection state are only known after mount.
    /* eslint-disable react-hooks/set-state-in-effect */
    setName(window.localStorage.getItem(NAME_KEY) ?? "");
    setOnline(navigator.onLine);
    /* eslint-enable react-hooks/set-state-in-effect */
    const set = () => setOnline(navigator.onLine);
    window.addEventListener("online", set);
    window.addEventListener("offline", set);
    return () => { window.removeEventListener("online", set); window.removeEventListener("offline", set); };
  }, []);

  useEffect(() => {
    const tick = () => setNow(new Date());
    tick();
    const timer = window.setInterval(tick, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const rounds = list.data?.rounds ?? [];
  const items = now ? dueList(rounds.filter((r) => !team || r.schedule?.team_id === team), now, box.queue) : [];
  const periodOf = (r: Round) => (now ? dueList([r], now, box.queue)[0].period : null);

  const onToken = useCallback(async (token: string) => {
    if (!scanFor) return;
    try {
      const m = await resolveToken(token);
      if (!coversMachine(scanFor, m.machine_id, m.line_id)) { setError(`${m.machine_name} is not on “${scanFor.title}”. Scan a machine of this round.`); return; }
      setError(null);
      setOpen({ round: scanFor, scanned: true });
      setScanFor(null);
    } catch (e) { setError(e instanceof Error ? e.message : "That label did not open."); }
  }, [scanFor]);

  const back = () => { setOpen(null); setScanFor(null); setError(null); };
  const result = last ? box.results[last] : undefined;
  const waiting = box.queue.filter((q) => q.status === "waiting").length;
  const rejected = box.queue.filter((q) => q.status === "rejected");
  const s = waiting === 1 ? "" : "s";

  return (
    <main data-bare-page className="min-h-screen bg-canvas text-ink">
      <div className="mx-auto max-w-3xl space-y-4 px-4 py-3">
        <nav className="flex items-center justify-between gap-3">
          {open || scanFor ? <BigButton onClick={back}>← Rounds</BigButton> : <Link href="/floor" className="min-h-12 content-center font-semibold underline">← Floor</Link>}
          <h1 className="text-lg font-bold">Operator rounds</h1>
        </nav>
        <p role="status" data-testid="round-sync" className={cx("rounded-lg border-2 px-3 py-2 text-base font-semibold", waiting || !online ? "border-accent bg-accent-soft" : "border-success bg-success-soft")}>
          {!online ? (waiting ? `No connection. ${waiting} round${s} waiting to send.` : "No connection. You can still do a round.")
            : waiting ? `${waiting} round${s} waiting to send.` : "All rounds sent."}
        </p>
        {rejected.map((q) => (
          <div key={q.run.client_id} role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-danger bg-surface px-3 py-2">
            <span>{q.title} was not accepted: {q.error}</span><BigButton tone="danger" onClick={() => discardRun(q.run.client_id)}>Discard</BigButton>
          </div>
        ))}
        {(where.error != null || list.error != null) && <ErrorNotice error={where.error ?? list.error} />}

        {open ? (
          <RunView key={open.round.section_id} round={open.round} scanned={open.scanned} period={periodOf(open.round)} name={name}
            onName={(n) => { setName(n); try { window.localStorage.setItem(NAME_KEY, n); } catch { /* ignore */ } }}
            onDone={(run) => { box.add(run); setLast(run.run.client_id); setOpen(null); window.scrollTo(0, 0); }} />
        ) : scanFor ? (
          <div className="space-y-3">
            <h2 className="text-xl font-bold">Scan the machine to start “{scanFor.title}”</h2>
            <Scanner onToken={onToken} />
            {error && <p role="alert" className="text-base font-semibold text-danger">{error}</p>}
            <button type="button" className="min-h-12 text-base font-semibold underline" onClick={() => { setOpen({ round: scanFor, scanned: false }); setScanFor(null); }}>
              The label will not scan: start without it
            </button>
          </div>
        ) : (
          <>
            {last && (
              <div role="status" data-testid="round-saved" className="rounded-lg border-2 border-success bg-success-soft px-3 py-2 text-base">
                <p className="font-bold">Round saved.</p>
                {!result && <p>It is sent when there is a connection; any tickets are raised then.</p>}
                {result?.tickets?.map((t) => (
                  <p key={t.checkpoint_id}><Link className="font-semibold underline" href={`/tickets/${t.ticket_id}`}>Ticket {t.number}</Link>: {t.label}{t.created ? "" : " (already open, note added)"}</p>
                ))}
              </div>
            )}
            {list.data && list.data.teams.length > 0 && (
              <label className="block text-sm font-semibold">Team
                <select value={team} onChange={(e) => setTeam(e.target.value)} className="ml-2 min-h-12 rounded-lg border-2 border-ink/60 bg-surface px-2 text-base">
                  <option value="">All teams</option>
                  {list.data.teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </label>
            )}
            <Section title="Due list" count={list.data && now ? items.length : undefined}>
              {!list.data || !now ? <Skeleton className="h-24 w-full" /> : items.length === 0 ? (
                <p className="text-base text-ink-muted">No rounds yet. Write one on a line’s Rounds page; it appears here once approved.</p>
              ) : (
                <ul className="space-y-2" aria-label="Rounds">
                  {items.map(({ round, status, period }) => (
                    <li key={round.section_id} data-testid="due-round" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-ink/40 p-3">
                      <div>
                        <p className="text-base font-bold">{round.title}</p>
                        <p className="text-sm text-ink-muted">
                          {round.line_name} · {round.checkpoints.length} checks
                          {period && (status === "due" || status === "overdue") ? ` · by ${new Date(period.end).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : ""}
                        </p>
                        <span className={cx("mt-1 inline-block rounded-md border-2 px-2 text-sm font-semibold", CHIP[status][1])}>{CHIP[status][0]}</span>
                      </div>
                      <BigButton tone={status === "due" || status === "overdue" ? "primary" : "secondary"} aria-label={`Start ${round.title}`}
                        onClick={() => { setLast(null); setError(null); setScanFor(round); }}>Start</BigButton>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </>
        )}
      </div>
    </main>
  );
}
