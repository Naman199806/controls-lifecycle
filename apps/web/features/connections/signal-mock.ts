/** Offline stand-in for the signal approval API (no API configured). SAMPLE data: an invented line of three fillers
 *  and a capper. Values are made up; nothing is read from any plant. */
import type { ApproveItem, SignalGroup, SignalItem, SignalPlan } from "./signal-groups";

const CONN = "conn-sample";
const MACHINES = [
  { id: "m-filler-1", name: "Filler 1" }, { id: "m-filler-2", name: "Filler 2" }, { id: "m-filler-3", name: "Filler 3" },
  { id: "m-capper", name: "Capper" },
];
const SIGNALS = [
  { role: "run_state", tag: "State", value: "1" }, { role: "good_count", tag: "GoodCount", value: "18240" },
  { role: "fault_code", tag: "FaultCode", value: "0" },
];

interface Row { item: SignalItem; spelled: string | null; approval: string | null }

function rows(): Row[] {
  const make = (path: string, s: (typeof SIGNALS)[number], machine: { id: string; name: string } | null, value = s.value) => ({
    item: {
      connection_id: CONN, connection: "Sample filler PLC", address: `ns=2;s=${path}.${s.tag}`, name: `Line/${path}.${s.tag}`,
      tag: s.tag, role: s.role, machine_id: machine?.id ?? null, machine_name: machine?.name ?? null, value,
      read_at: new Date(Date.now() - 3000).toISOString(), why: [],
    } as SignalItem,
    spelled: machine ? null : path, approval: null,
  });
  const out: Row[] = SIGNALS.flatMap((s) => MACHINES.slice(0, 3).map((m) => make(m.name, s, m)));
  out.push(make("Caper", SIGNALS[0], null));
  const odd = make("Capper", { role: "run_state", tag: "State", value: "17" }, MACHINES[3]);
  odd.item.why = [{ code: "bad_value", data: { value: "17" } }];
  odd.item.address += "2";
  out.push(odd);
  return out;
}

export function signalMock() {
  const all = rows();
  let status = "tested";
  let seq = 0;
  const byName = (role: string) => all.filter((r) => r.item.role === role && !r.approval && !r.spelled && !r.item.why?.length);

  const api = {
    plan(lineId: string): SignalPlan {
      const groups: SignalGroup[] = SIGNALS.map((s) => {
        const items = byName(s.role).map((r) => r.item);
        const stuck = items.find((i) => i.machine_name === "Filler 3");
        return {
          key: `${s.role}|${s.tag.toLowerCase()}|number|filler`, role: s.role, tag: s.tag, kind: "Filler", items,
          held: stuck && s.role !== "fault_code" ? [{ machine_id: stuck.machine_id!, machine_name: "Filler 3", code: "still" }] : [],
          ideal_cycle_seconds: null,
          states: s.role === "run_state" ? { running: ["1"], stopped: ["0"], faulted: ["3"], idle: ["2"] } : null,
        };
      }).filter((g) => g.items.length);
      const asked = all.filter((r) => r.spelled && !r.approval);
      const approved = [...new Set(all.map((r) => r.approval).filter(Boolean))].map((id) => {
        const items = all.filter((r) => r.approval === id).map((r) => r.item);
        return { approval_id: id!, role: items[0].role, tag: items[0].tag, items };
      });
      const mapped = all.filter((r) => r.approval).length;
      return {
        line_id: lineId, line_name: "Sample line", machines: MACHINES,
        connections: [{ id: CONN, label: "Sample filler PLC", status: status === "on" || !mapped ? status : "mapped", mapped }],
        names: asked.length ? [{ name: asked[0].spelled!, closest_machine_id: "m-capper", items: asked.map((r) => r.item) }] : [],
        singles: all.filter((r) => !r.spelled && !r.approval && r.item.why?.length).map((r) => r.item),
        groups, approved, by_hand: 0,
      };
    },
    approve(_lineId: string, body: { group_key?: string | null; items: ApproveItem[] }) {
      const approval_id = `approval-${++seq}`;
      for (const want of body.items) {
        const row = all.find((r) => r.item.address === want.address && !r.approval);
        if (!row) throw new Error("That signal is no longer waiting. Look at the list again.");
        row.approval = approval_id;
      }
      return { approval_id, signals: body.items.length };
    },
    undo(_lineId: string, body: { approval_id: string; machine_id?: string | null }) {
      const gone = all.filter((r) => r.approval === body.approval_id && (!body.machine_id || r.item.machine_id === body.machine_id));
      for (const r of gone) r.approval = null;
      return { approval_id: body.approval_id, signals: gone.length };
    },
    answer(name: string, machineId: string) {
      const machine = MACHINES.find((m) => m.id === machineId)!;
      for (const r of all.filter((x) => x.spelled === name)) {
        r.spelled = null;
        r.item.machine_id = machine.id;
        r.item.machine_name = machine.name;
      }
    },
    turnOn() { status = "on"; },
  };
  return api;
}
