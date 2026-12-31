"use client";
/**
 * One queue for both modes. With the API configured every read and write goes to /department-work. In the demo the
 * requests are ordinary demo tickets (so they are in the ticket list too) plus a little department data kept in this
 * browser, with the rules in ./logic. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
 */
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { listPlants } from "@/features/plants/api";
import { createProject } from "@/features/projects/api";
import { SERVER_MODE } from "@/features/tickets/server-store";
import { useMe, useNowMs, usePeople, useTickets } from "@/features/tickets/store";
import type { Person, Ticket } from "@/features/tickets/types";
import { api } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import { SAMPLE_PERSON, SAMPLE_REQUESTS, sampleStops } from "./fake";
import {
  approvalOf, breachCount, cleanForm, existingDue, EXISTING_KIND_DEPARTMENT, kindOf, needsEscalation, slaDue, titleFor,
  words, type Approval, type Decision, type DepartmentKey, type StopPart,
} from "./logic";
import { useMayRead } from "@/features/access/may-read";

export interface Row {
  id: string; number: string; title: string; status: Ticket["status"]; wait_reason: Ticket["wait_reason"]; priority: Ticket["priority"];
  owner: Person; assignees: Person[]; line_id: string | null; machine_id?: string | null;
  kind_key: string; details: Record<string, string>; created_at: string; breaches: number; author_name: string;
  approval: Approval | null;
  project_id: string | null;
  outcome: { state: string; minutes_per_month: number | null; savings_per_month: number | null } | null;
}

export interface Queue {
  ready: boolean; rows: Row[]; stops: StopPart[]; error: string;
  create: (kindKey: string, form: Record<string, string>, lineId?: string | null, sourceId?: string) => Promise<boolean>;
  decide: (row: Row, team: string, decision: Decision, comment: string) => Promise<void>;
  setPpap: (row: Row, status: string) => Promise<void>;
  toProject: (row: Row, lineId: string) => Promise<void>;
  tagStop: (stop: StopPart, department: string | null) => Promise<void>;
}

const message = (e: unknown) => (e instanceof Error ? e.message : "That did not work.");

/* ---------- server ---------- */

type ApiItem = components["schemas"]["DepartmentItemOut"];
type ApiRequest = components["schemas"]["DepartmentRequestOut"];

function rowFromApi(i: ApiItem & Partial<Pick<ApiRequest, "approval" | "outcome">>): Row {
  const t = i.ticket;
  return {
    id: t.id, number: t.code, title: t.title, status: t.status, wait_reason: t.wait_reason ?? null, priority: t.priority,
    owner: { id: t.owner.user_id, name: t.owner.name }, assignees: t.assignees.map((a) => ({ id: a.user_id, name: a.name })),
    line_id: t.line_id ?? null, machine_id: t.machine_id ?? null, kind_key: i.kind_key, details: i.details, created_at: t.created_at, breaches: i.breaches,
    author_name: i.author_name, project_id: i.project_id ?? null,
    approval: (i.approval as Approval | null | undefined) ?? null, outcome: i.outcome ?? null,
  };
}

function useServerQueue(department: DepartmentKey): Queue {
  const me = useMe();
  const [state, setState] = useState<{ ready: boolean; rows: Row[]; stops: StopPart[]; error: string }>({ ready: false, rows: [], stops: [], error: "" });
  const [tick, setTick] = useState(0);
  const plant = useRef<string | null>(null);
  const meRef = useRef(me);
  useEffect(() => { meRef.current = me; });
  const may = useMayRead(`/departments/${department}/work`);

  useEffect(() => {
    let live = true;
    if (may === undefined) return;
    (async () => {
      try {
        plant.current ??= (await listPlants())[0]?.id ?? null;
        const p = plant.current;
        if (!p || !may) { if (live) setState({ ready: true, rows: [], stops: [], error: "" }); return; }
        // A second breach escalates when leadership looks; a read-only person just sees what is already there.
        if (department === "plant_leadership") await api.post(`/plants/${p}/department-work/escalate`, { body: { your_name: meRef.current.name } }).catch(() => {});
        const q = await api.get<{ items: ApiItem[] }>(`/departments/${department}/work`, { query: { plant_id: p, limit: 200 } });
        const rows = await Promise.all(q.items.map(async (i) =>
          i.kind_key === "eng_change" || (i.kind_key === "ci_idea" && i.project_id)
            ? rowFromApi(await api.get<ApiRequest>(`/department-work/${i.ticket.id}`)) : rowFromApi(i)));
        const stops = await api.get<StopPart[]>(`/plants/${p}/stop-causes`, { query: { limit: 50 } }).catch(() => []);
        if (live) setState({ ready: true, rows, stops, error: "" });
      } catch (e) { if (live) setState((s) => ({ ...s, ready: true, error: message(e) })); }
    })();
    return () => { live = false; };
  }, [department, tick, may]);

  const run = useCallback(async (fn: () => Promise<unknown>) => {
    try { await fn(); setTick((t) => t + 1); return true; } catch (e) { setState((s) => ({ ...s, error: message(e) })); return false; }
  }, []);
  const your_name = me.name;
  return {
    ...state,
    create: (kind_key, form, lineId, sourceId) => run(() => api.post(`/plants/${plant.current}/department-work`, { body: { your_name, kind_key, form, line_id: lineId || null, source_ticket_id: sourceId ?? null } })),
    decide: async (row, team, decision, comment) => { await run(() => api.post(`/department-work/${row.id}/decisions`, { body: { your_name, team_id: team, decision, comment } })); },
    setPpap: async (row, status) => { await run(() => api.post(`/department-work/${row.id}/ppap-status`, { body: { your_name, status } })); },
    toProject: async (row, lineId) => { await run(() => api.post(`/department-work/${row.id}/project`, { body: { your_name, line_id: lineId || null } })); },
    tagStop: async (stop, key) => { await run(() => api.put(`/stops/${stop.stop_id}/cause`, { body: { your_name, department_key: key, segment: stop.segment } })); },
  };
}

/* ---------- demo ---------- */

interface Meta {
  kind_key: string; details: Record<string, string>; created_at: string; author: Person;
  decisions: { team: string; decision: Decision; by_name: string; comment: string }[];
  project_id: string | null; source_id: string | null;
}
const META = "racklore.department.v1";
const SEEDED = "racklore.department.seeded.v1";
const TAGS = "racklore.department.stopcauses.v1";
const listeners = new Set<() => void>();
/** Tickets being escalated right now: the list re-renders before the new escalation is saved. */
const escalating = new Set<string>();
const memory = new Map<string, string>();
const read = (k: string) => { try { return memory.get(k) ?? window.localStorage.getItem(k) ?? ""; } catch { return memory.get(k) ?? ""; } };
const write = (k: string, v: string) => {
  try { window.localStorage.setItem(k, v); memory.delete(k); } catch { memory.set(k, v); }
  listeners.forEach((f) => f());
};
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
const parse = <T,>(raw: string, empty: T): T => { try { return raw ? (JSON.parse(raw) as T) : empty; } catch { return empty; } };
const useStored = (key: string) => useSyncExternalStore(subscribe, () => read(key) || "{}", () => "");
const allMeta = () => parse<Record<string, Meta>>(read(META), {});
const saveMeta = (id: string, m: Meta) => write(META, JSON.stringify({ ...allMeta(), [id]: m }));

function useDemoQueue(department: DepartmentKey): Queue {
  const me = useMe();
  const people = usePeople();
  const { ready, tickets, create: createTicket, act } = useTickets();
  const rawMeta = useStored(META);
  const rawTags = useStored(TAGS);
  const [error, setError] = useState("");
  const nowMs = useNowMs();

  const make = useCallback(async (kindKey: string, form: Record<string, string>, o: { lineId?: string | null; sourceId?: string; author?: Person; hoursAgo?: number } = {}) => {
    const k = kindOf(kindKey)!;
    const cleaned = cleanForm(kindKey, form);
    if (!cleaned.ok) { setError(cleaned.message); return false; }
    const author = o.author ?? me;
    const created = Date.now() - (o.hoursAgo ?? 0) * 3_600_000;
    try {
      const t = await createTicket({
        title: titleFor(kindKey, cleaned.form), kind: k.ticketKind, owner: author, team: k.team, labels: [kindKey],
        line_id: o.lineId ?? null, priority: kindKey === "escalation" ? "high" : "normal",
        due_on: new Date(slaDue(kindKey, created, cleaned.form)).toISOString().slice(0, 10),
        description: k.fields.filter((f) => cleaned.form[f.key]).map((f) => `${f.label}: ${cleaned.form[f.key]}`).join("\n"),
      });
      saveMeta(t.id, { kind_key: kindKey, details: cleaned.form, created_at: new Date(created).toISOString(), author, decisions: [], project_id: cleaned.form.project_id ?? null, source_id: o.sourceId ?? null });
      setError("");
      return true;
    } catch (e) { setError(message(e)); return false; }
  }, [createTicket, me]);

  // Sample requests, once per browser.
  useEffect(() => {
    if (!ready || read(SEEDED)) return;
    write(SEEDED, "1");
    void (async () => { for (const s of SAMPLE_REQUESTS) await make(s.kind, s.form, { author: SAMPLE_PERSON, hoursAgo: s.hoursAgo }); })();
  }, [ready, make]);

  // Two breaches escalate, once per ticket (restricted tickets stay out).
  useEffect(() => {
    if (!ready || department !== "plant_leadership" || !read(SEEDED)) return;
    const meta = allMeta();
    const escalated = new Set(Object.values(meta).map((m) => m.source_id).filter(Boolean));
    const now = Date.now();
    const due = tickets.filter((t) => {
      const m = meta[t.id];
      if (t.status === "done" || t.status === "verified" || t.restricted || m?.kind_key === "escalation" || escalated.has(t.id) || escalating.has(t.id)) return false;
      const created = Date.parse(m?.created_at ?? t.created_at);
      return needsEscalation(created, m ? slaDue(m.kind_key, created, m.details) : existingDue(t.kind, created, t.due_on), now);
    });
    const batch = due.slice(0, 10);
    batch.forEach((t) => escalating.add(t.id));
    void (async () => { for (const t of batch) await make("escalation", { reason: `${t.number} has breached its SLA twice.` }, { sourceId: t.id }); })();
  }, [ready, department, tickets, make]);

  const rows = useMemo<Row[]>(() => {
    const meta = parse<Record<string, Meta>>(rawMeta, {});
    return tickets.filter((t) => t.status !== "done" && t.status !== "verified").flatMap((t): Row[] => {
      const m = meta[t.id];
      if ((m ? kindOf(m.kind_key)?.department : EXISTING_KIND_DEPARTMENT[t.kind]) !== department) return [];
      const created = Date.parse(m?.created_at ?? t.created_at);
      const due = m ? slaDue(m.kind_key, created, m.details) : existingDue(t.kind, created, t.due_on);
      return [{
        id: t.id, number: t.number, title: t.title, status: t.status, wait_reason: t.wait_reason, priority: t.priority, owner: t.owner,
        assignees: t.assignees, line_id: t.line_id, kind_key: m?.kind_key ?? t.kind, details: m?.details ?? {}, created_at: new Date(created).toISOString(),
        breaches: breachCount(created, due, nowMs), author_name: m?.author.name ?? t.created_by.name,
        approval: m?.kind_key === "eng_change" ? approvalOf(m.decisions) : null, project_id: m?.project_id ?? null,
        outcome: m?.project_id ? { state: "no_data", minutes_per_month: null, savings_per_month: null } : null,
      }];
    }).sort((a, b) => a.created_at.localeCompare(b.created_at));
  }, [tickets, rawMeta, department, nowMs]);

  const stops = useMemo(() => {
    const tags = parse<Record<string, string>>(rawTags, {});
    return rawTags ? sampleStops().map((s) => ({ ...s, department_key: tags[s.stop_id] ?? null })) : [];
  }, [rawTags]);

  return {
    ready: ready && rawMeta !== "" && people.length > 0, rows, stops, error,
    create: (kindKey, form, lineId, sourceId) => make(kindKey, form, { lineId, sourceId }),
    decide: async (row, team, decision, comment) => {
      const m = allMeta()[row.id];
      if (!m) return;
      if (m.author.id === me.id) { setError("You asked for this change, so another person decides it."); return; }
      if (decision !== "approve" && !comment.trim()) { setError("Give the reason (reject) or say what to change (changes)."); return; }
      const decisions = [...m.decisions, { team, decision, by_name: me.name, comment: comment.trim() }];
      saveMeta(row.id, { ...m, decisions });
      setError("");
      act([row.id], { kind: "comment", text: `${team} ${decision === "approve" ? "approved" : decision === "reject" ? "rejected" : "asked for changes"}${comment.trim() ? `: ${comment.trim()}` : ""}` });
      if (decision === "reject") act([row.id], { kind: "status", to: "done", close_reason: "wont_fix" });
    },
    setPpap: async (row, status) => {
      const m = allMeta()[row.id];
      if (!m) return;
      saveMeta(row.id, { ...m, details: { ...m.details, status } });
      act([row.id], { kind: "comment", text: `PPAP status: ${words(status)}` });
    },
    toProject: async (row, lineId) => {
      const m = allMeta()[row.id];
      if (!m || m.project_id) return;
      if (!lineId) { setError("Pick the line the project is on."); return; }
      try {
        const p = await createProject(lineId, { title: row.title.replace(/^Improvement idea: /, ""), kind: "improvement", owner_name: me.name, status: "planned", description: `Idea by ${m.author.name} (ticket ${row.number}).` });
        saveMeta(row.id, { ...m, project_id: p.id });
        setError("");
      } catch (e) { setError(message(e)); }
    },
    tagStop: async (stop, key) => {
      const tags = parse<Record<string, string>>(read(TAGS), {});
      if (key) tags[stop.stop_id] = key; else delete tags[stop.stop_id];
      write(TAGS, JSON.stringify(tags));
    },
  };
}

/** SERVER_MODE is fixed for the page load, so the same hooks run on every render. */
export const useDepartmentQueue: (d: DepartmentKey) => Queue = SERVER_MODE ? useServerQueue : useDemoQueue;
