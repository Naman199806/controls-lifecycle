/** Offline stand-in for the /connections API (no API configured): a synthetic filler line, made up values. */
import type { BrowseResult, ConnEvent, Connection, ConnectionKind, Counter, CounterSetting, Health, MapItem, Preview, PreviewEvent } from "./types";

const ADDR = (k: ConnectionKind, tag: string) =>
  k === "opcua" ? `ns=2;s=Line1.Filler.${tag}` : k === "mqtt" ? `spBv1.0/Plant/Line1Edge/Filler/${tag}` : `Line1.Filler.${tag}`;

const TAGS = ["State", "GoodCount", "RejectCount", "FaultCode", "Speed", "Temperature", "Recipe"];
const ROLE_OF: Record<string, MapItem["role"]> = {
  State: "run_state", GoodCount: "good_count", RejectCount: "reject_count", FaultCode: "fault_code", Speed: "speed",
};

function config(c: Pick<Connection, "id" | "kind" | "endpoint_label" | "line_name">): string {
  return `# ${c.endpoint_label} (${c.kind}), line ${c.line_name}\napi_url = "<this API, https://...>"\n` +
    `api_key_env = "COLLECTOR_API_KEY"\nconnection_id = "${c.id}"\nstate_dir = "state"\n\n[source]\nkind = "${c.kind}"\n` +
    `endpoint = "opc.tcp://<server>:4840"\nusername = "<read-only user>"\npassword_env = "OPCUA_PASSWORD"\n`;
}

interface State {
  conns: Connection[]; maps: Record<string, MapItem[]>; events: Record<string, ConnEvent[]>; seq: number;
  counters: Record<string, CounterSetting>;
}

export function mockStore(now: () => number = () => Date.now()) {
  const st: State = { conns: [], maps: {}, events: {}, seq: 0, counters: {} };
  const iso = (ms: number) => new Date(ms).toISOString();
  const log = (id: string, kind: string, detail: Record<string, unknown> = {}) =>
    (st.events[id] ??= []).unshift({ kind, detail, at: iso(now()) });
  const find = (id: string) => {
    const c = st.conns.find((x) => x.id === id);
    if (!c) throw new Error("Connection not found");
    return c;
  };

  /** Sample: the good counter is a 16-bit one that has started again; the reject counter has not yet. */
  const counter = (id: string, m: MapItem): Counter => {
    const set = st.counters[`${id} ${m.address}`];
    const good = m.role === "good_count";
    const found = !set?.reset_by_hand && good ? (set?.limit ?? 32_767) : null;
    return {
      address: m.address, machine_id: m.machine_id, machine_name: "Filler PLC cell", role: m.role,
      data_type: good ? "Int16" : null, set_limit: set?.limit ?? null, reset_by_hand: set?.reset_by_hand ?? false,
      found_limit: found, seen: found ? 4 : 0, last_at: found ? iso(now() - 3 * 3_600_000) : null,
    };
  };
  const counted = (id: string) => (st.maps[id] ?? []).filter((m) => m.role === "good_count" || m.role === "reject_count");

  const api = {
    counters(id: string): Counter[] {
      find(id);
      return counted(id).map((m) => counter(id, m));
    },
    setCounter(id: string, body: CounterSetting): Counter {
      const m = counted(id).find((x) => x.address === body.address);
      if (!m) throw new Error("That address is not mapped as a counter");
      st.counters[`${id} ${body.address}`] = body;
      log(id, "counter", { ...body });
      return counter(id, m);
    },
    list(lineId?: string): Connection[] {
      return st.conns.filter((c) => !lineId || c.line_id === lineId);
    },
    get: find,
    create(body: { line_id: string; kind: ConnectionKind; endpoint_label: string }, lineName: string): Connection {
      const id = `conn-${++st.seq}`;
      const c: Connection = {
        id, line_id: body.line_id, line_name: lineName, kind: body.kind, endpoint_label: body.endpoint_label.trim(),
        status: "draft", last_seen: null, health: { collector: "waiting", waiting_for: "setup" }, automation: { open_incident_on_fault: false }, mapped: 0,
        browsed: 0, created_at: iso(now()), collector_config: "",
      };
      c.collector_config = config(c);
      st.conns.push(c);
      log(id, "created", { kind: body.kind });
      return c;
    },
    /** What the collector would report after `python -m collector.mapping test`. */
    test(id: string): Connection {
      const c = find(id);
      c.status = c.status === "draft" ? "tested" : c.status;
      c.browsed = TAGS.length;
      c.health = { collector: "up" };
      c.last_seen = iso(now());
      log(id, "tested", { browsed: TAGS.length });
      return c;
    },
    browse(id: string, machines: { id: string; name: string }[]): BrowseResult {
      const c = find(id);
      const m = machines[0];
      const items = c.browsed ? TAGS.map((t) => ({ address: ADDR(c.kind, t), name: `Line1/Filler/${t}` })) : [];
      return {
        items, machines,
        suggestions: items.filter((i) => ROLE_OF[i.name!.split("/").pop()!]).map((i) => ({
          address: i.address, name: i.name!, role: ROLE_OF[i.name!.split("/").pop()!], machine_id: m?.id ?? null,
          machine_name: m?.name ?? null, why: `name has '${i.name!.split("/").pop()!.toLowerCase()}'`, confirmed: false,
        })),
      };
    },
    getMap(id: string): MapItem[] {
      return st.maps[id] ?? [];
    },
    putMap(id: string, items: MapItem[]): MapItem[] {
      const c = find(id);
      st.maps[id] = items.map((i) => ({ ...i, last_value: i.role === "run_state" ? "1" : i.role === "good_count" ? "18240" : null,
        last_seen: iso(now() - 4000) }));
      c.mapped = items.length;
      if (c.status === "draft" || c.status === "tested") c.status = "mapped";
      log(id, "mapped", { signals: items.length });
      return st.maps[id];
    },
    preview(id: string, minutes = 10): Preview {
      find(id);
      const end = now(), start = end - minutes * 60_000;
      const at = (f: number) => iso(start + f * (end - start));
      const mid = st.maps[id]?.[0]?.machine_id ?? "mach-filler";
      const ev = (state: PreviewEvent["state"], a: number, b: number, code: string | null = null, text: string | null = null): PreviewEvent => ({
        machine_id: mid, machine_name: "Filler PLC cell", state, start: at(a), end: at(b), minutes: Math.round((b - a) * minutes * 10) / 10,
        reason_code: code, reason_text: text, planned: false, refs: [`${ADDR("opcua", "State")}@${at(a)}`],
      });
      return {
        start: iso(start), end: iso(end), window_minutes: minutes, signals: 412,
        events: [ev("running", 0, 0.42), ev("faulted", 0.42, 0.55, "F12", "Jam at infeed"), ev("running", 0.55, 0.81),
          ev("idle", 0.81, 0.86, null, "Idle (starved or blocked)"), ev("running", 0.86, 1)],
        machines: [{
          machine_id: mid, machine_name: "Filler PLC cell", availability: 0.82, performance: 0.91, quality: 0.986, oee: 0.736,
          good: 1480, reject: 21, downtime_minutes: 1.8, planned_minutes: 0, mtbf_minutes: 4.1, mttr_minutes: 0.9, failures: 2,
          avg_speed: 148, formula: { oee: "OEE = availability x performance x quality = 82.0% x 91.0% x 98.6% = 73.6%" },
        }],
        warnings: [], source: "Event and counter rules: brief 113 (rules.signals). KPI definitions: ISO 22400-2:2014.",
      };
    },
    setStatus(id: string, on: boolean): Connection {
      const c = find(id);
      c.status = on ? "on" : "off";
      log(id, on ? "on" : "off");
      return c;
    },
    setAutomation(id: string, open: boolean): Connection {
      const c = find(id);
      c.automation = { open_incident_on_fault: open };
      log(id, "automation", c.automation);
      return c;
    },
    health(id: string): Health {
      const c = find(id);
      const sig = (st.maps[id] ?? []).map((m) => ({ address: m.address, role: m.role, machine_name: "Filler PLC cell",
        last_value: m.last_value ?? null, last_seen: m.last_seen ?? null, stale: false }));
      return { status: c.browsed ? "ok" : "degraded", collector: c.browsed ? "up" : "waiting",
        last_seen: c.last_seen, stale: [], gaps: [], clock_drift_seconds: 0.4, buffered: 0,
        warnings: c.browsed ? [] : ["waiting for its password on the plant PC"],
        alert: null, signals: sig };
    },
    events(id: string): ConnEvent[] {
      return st.events[id] ?? [];
    },
  };
  return api;
}

/** The demo company starts with one line connected (so the list and Performance story have data). */
export function seededMockStore() {
  const m = mockStore();
  const c = m.create({ line_id: "line-a1", kind: "opcua", endpoint_label: "Filler line 1 KepServer" }, "Filler line 1");
  m.test(c.id);
  const b = m.browse(c.id, [{ id: "mach-filler", name: "Filler PLC cell" }]);
  m.putMap(c.id, b.suggestions.map((s) => ({ address: s.address, machine_id: s.machine_id!, role: s.role,
    params: s.role === "good_count" ? { ideal_cycle_seconds: 0.4 } : {} })));
  m.setStatus(c.id, true);
  return m;
}
