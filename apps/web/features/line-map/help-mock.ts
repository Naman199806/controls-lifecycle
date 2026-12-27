/** Sample data for the offline build (brief 344). Invented. "On it" is kept in this browser, so a floor TV tab beside the
 *  map shows it too. */
import type { Claim, HelpSender } from "./help-logic";
import type { Help, HelpHistory, HelpStep } from "./help-api";
import { sampleFix } from "./sample-line";

/** What the map already shows about the machine; the sample card is written around it. */
export interface Hint { name: string; stopped: boolean; reason: string | null; since: string | null }

const KEY = "cl.mock-on-it.v1";
type Stored = Record<string, Omit<Claim, "machine_id">>;

function read(): Stored {
  try { return JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as Stored; } catch { return {}; }
}
function write(v: Stored) {
  try { window.localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* storage off: this tab only forgets */ }
}

export const mockLineOnIt = async (): Promise<Claim[]> => Object.entries(read()).map(([machine_id, c]) => ({ machine_id, ...c }));

/** Fixes "saved" in this page's lifetime, shown as the newest earlier fix. */
const saved = new Map<string, HelpHistory[]>();

export const mockHelpSender: HelpSender = {
  async take(id, body) {
    const all = read();
    all[id] ??= { user_name: body.your_name, taken_at: body.at, mine: true };
    write(all);
    return { on_it: all[id] };
  },
  async release(id) {
    const all = read();
    delete all[id];
    write(all);
  },
  async fix(id, body) {
    const what = body.fix_text || body.cause;
    const now = new Date().toISOString();
    saved.set(id, [{ what, source: "ticket", times: 1, last_at: now, dates: [now], parts: body.parts, ticket_number: 1042, href: "/tickets", closed: false }, ...(saved.get(id) ?? [])]);
    await mockHelpSender.release(id, { at: now });
  },
  async ask() { /* sample: nobody is really asked */ },
};

const days = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();

const KNOWN: Record<string, { history: HelpHistory[]; step?: HelpStep }> = {
  "Film broke": {
    history: [{ what: "Threaded the film again and reset the roller tension", source: "ticket", times: 3, last_at: days(4), dates: [days(4), days(12), days(31)], parts: ["FILM-ROLLER-60"], ticket_number: 1031, href: "/tickets", closed: false }],
  },
  "Bottle jam at infeed star wheel": {
    history: [{ what: "Cleared the star wheel and reset the guide rail to the mark", source: "ticket", times: 2, last_at: days(5), dates: [days(5), days(19)], parts: ["BRG-6204"], ticket_number: 1027, href: "/tickets", closed: false }],
    step: { text: "Stop the infeed, then clear the star wheel by hand with the guard open.", source: "sop", name: "Sample SOP: clearing the infeed", page: null, href: null },
  },
};

const STOCK: Record<string, { on_hand: number | null; bin: string | null; description: string }> = {
  "FILM-ROLLER-60": { on_hand: 1, bin: "Cage A2", description: "Film tension roller" },
  "BRG-6204": { on_hand: 0, bin: "Drawer 14", description: "Star wheel bearing" },
};

export async function mockHelp(machineId: string, hint: Hint): Promise<Help> {
  const known = hint.reason ? KNOWN[hint.reason] : undefined;
  const history = hint.stopped ? [...(saved.get(machineId) ?? []), ...(known?.history ?? [])] : [];
  const fix = sampleFix(hint.reason);
  const step = !hint.stopped ? null : fix ? { text: fix, source: "fault_list" as const, name: "Sample fix list", page: null, href: null } : known?.step ?? null;
  const parts = [...new Set(history.flatMap((h) => h.parts))].map((part) => ({
    part, catalog_number: part, description: STOCK[part]?.description ?? null, on_hand: STOCK[part]?.on_hand ?? null,
    bin: STOCK[part]?.bin ?? null, counted_at: STOCK[part] ? days(3) : null,
  }));
  const claim = read()[machineId];
  return {
    machine_id: machineId, name: hint.name, state: hint.stopped ? "stopped" : "running", stopped: hint.stopped,
    since: hint.stopped ? hint.since : null, stop_id: hint.stopped ? `sample-stop-${machineId}` : null,
    fault_code: null, reason_text: hint.stopped ? hint.reason : null, history, parts, first_step: step,
    manual: hint.stopped && hint.reason ? { name: "Sample operator manual.pdf", page: 12, href: `/machines/${encodeURIComponent(machineId)}/manuals` } : null,
    ask: hint.stopped && !history.length ? { team: "Maintenance", person: "Sample technician" } : null,
    on_it: claim ? { machine_id: machineId, ...claim } : null, can_release: !!claim,
  };
}
