"use client";
/**
 * /floor/rounds (brief 218): what is due, scan the machine to start, do the round. Once opened with a connection the
 * page, the rounds and the photos stay on the phone; a finished round waits there until it can be sent.
 */
import { BarePage } from "@/components/shell/bare-page";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx, Skeleton } from "@/components/ui/primitives";
import { resolveToken } from "../floor/api";
import { Scanner } from "../floor/scan";
import { BigButton, Section } from "../floor/ui";
import { listPlants } from "../plants/api";
import { useLoad } from "../plants/use-load";
import { formatDate } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";
import { ME, useTickets } from "../tickets/store";
import { listRounds } from "./api";
import { coversMachine, dueList, type DueStatus } from "./logic";
import type { MakeTicket } from "./mock";
import { discardRun, useRoundOutbox } from "./outbox";
import { RunView } from "./run-view";
import type { Round } from "./types";

const PLANT_KEY = "racklore.rounds.plant.v1";
const NAME_KEY = "racklore.rounds.name.v1";
const CHIP: Record<DueStatus, string> = {
  overdue: "border-danger text-danger", due: "border-accent text-ink", unscheduled: "border-ink/40 text-ink-muted",
  done: "border-success text-success", late: "border-ink/60 text-ink", skipped: "border-danger text-danger",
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
  const { t: tr, locale } = useT();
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
      if (!coversMachine(scanFor, m.machine_id, m.line_id)) { setError(tr("rounds.not_on", { machine: m.machine_name, title: scanFor.title })); return; }
      setError(null);
      setOpen({ round: scanFor, scanned: true });
      setScanFor(null);
    } catch (e) { setError(e instanceof Error ? e.message : tr("rounds.label_failed")); }
  }, [scanFor, tr]);

  const back = () => { setOpen(null); setScanFor(null); setError(null); };
  const result = last ? box.results[last] : undefined;
  const waiting = box.queue.filter((q) => q.status === "waiting").length;
  const rejected = box.queue.filter((q) => q.status === "rejected");

  return (
    <main data-bare-page className="min-h-screen bg-canvas text-ink"><BarePage />
      <div className="mx-auto max-w-3xl space-y-4 px-4 py-3">
        <nav className="flex items-center justify-between gap-3">
          {open || scanFor ? <BigButton onClick={back}>{tr("rounds.back")}</BigButton> : <Link href="/floor" className="min-h-12 content-center font-semibold underline">{tr("rounds.floor")}</Link>}
          <h1 className="text-lg font-bold">{tr("rounds.title")}</h1>
        </nav>
        <p role="status" data-testid="round-sync" className={cx("rounded-lg border-2 px-3 py-2 text-base font-semibold", waiting || !online ? "border-accent bg-accent-soft" : "border-success bg-success-soft")}>
          {!online ? (waiting ? tr("rounds.offline_waiting", { n: waiting }) : tr("rounds.offline"))
            : waiting ? tr("rounds.waiting", { n: waiting }) : tr("rounds.all_sent")}
        </p>
        {rejected.map((q) => (
          <div key={q.run.client_id} role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-danger bg-surface px-3 py-2">
            <span>{tr("rounds.not_accepted", { title: q.title, error: q.error ?? "" })}</span><BigButton tone="danger" onClick={() => discardRun(q.run.client_id)}>{tr("rounds.discard")}</BigButton>
          </div>
        ))}
        {(where.error != null || list.error != null) && <ErrorNotice error={where.error ?? list.error} />}

        {open ? (
          <RunView key={open.round.section_id} round={open.round} scanned={open.scanned} period={periodOf(open.round)} name={name}
            onName={(n) => { setName(n); try { window.localStorage.setItem(NAME_KEY, n); } catch { /* ignore */ } }}
            onDone={(run) => { box.add(run); setLast(run.run.client_id); setOpen(null); window.scrollTo(0, 0); }} />
        ) : scanFor ? (
          <div className="space-y-3">
            <h2 className="text-xl font-bold">{tr("rounds.scan_to_start", { title: scanFor.title })}</h2>
            <Scanner onToken={onToken} />
            {error && <p role="alert" className="text-base font-semibold text-danger">{error}</p>}
            <button type="button" className="min-h-12 text-base font-semibold underline" onClick={() => { setOpen({ round: scanFor, scanned: false }); setScanFor(null); }}>
              {tr("rounds.no_label")}
            </button>
          </div>
        ) : (
          <>
            {last && (
              <div role="status" data-testid="round-saved" className="rounded-lg border-2 border-success bg-success-soft px-3 py-2 text-base">
                <p className="font-bold">{tr("rounds.saved")}</p>
                {!result && <p>{tr("rounds.saved_later")}</p>}
                {result?.tickets?.map((t) => (
                  <p key={t.checkpoint_id}><Link className="font-semibold underline" href={`/tickets/${t.ticket_id}`}>{tr("rounds.ticket", { n: t.number })}</Link>: {t.label}{t.created ? "" : tr("rounds.ticket_exists")}</p>
                ))}
              </div>
            )}
            {list.data && list.data.teams.length > 0 && (
              <label className="block text-sm font-semibold">{tr("rounds.team")}
                <select value={team} onChange={(e) => setTeam(e.target.value)} className="ml-2 min-h-12 rounded-lg border-2 border-ink/60 bg-surface px-2 text-base">
                  <option value="">{tr("rounds.all_teams")}</option>
                  {list.data.teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </label>
            )}
            <Section title={tr("rounds.due_list")} count={list.data && now ? items.length : undefined}>
              {!list.data || !now ? <Skeleton className="h-24 w-full" /> : items.length === 0 ? (
                <p className="text-base text-ink-muted">{tr("rounds.empty")}</p>
              ) : (
                <ul className="space-y-2" aria-label={tr("rounds.list")}>
                  {items.map(({ round, status, period }) => (
                    <li key={round.section_id} data-testid="due-round" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border-2 border-ink/40 p-3">
                      <div>
                        <p className="text-base font-bold">{round.title}</p>
                        <p className="text-sm text-ink-muted">
                          {tr("rounds.checks", { n: round.checkpoints.length, line: round.line_name ?? "" })}
                          {period && (status === "due" || status === "overdue") ? tr("rounds.by", { when: formatDate(locale, period.end, { weekday: "short", hour: "2-digit", minute: "2-digit" }) }) : ""}
                        </p>
                        <span className={cx("mt-1 inline-block rounded-md border-2 px-2 text-sm font-semibold", CHIP[status])}>{tr(`rounds.chip_${status}`)}</span>
                      </div>
                      <BigButton tone={status === "due" || status === "overdue" ? "primary" : "secondary"} aria-label={tr("rounds.start_aria", { title: round.title })}
                        onClick={() => { setLast(null); setError(null); setScanFor(round); }}>{tr("rounds.start")}</BigButton>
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
