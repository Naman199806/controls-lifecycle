/** Sample handovers for mock mode (no API configured). Synthetic and labelled as sample by the page. */
import type { Handover, HandoverWaiting } from "./types";

const LINE = "line-a1";
const iso = (msAgo: number, now = Date.now()) => new Date(now - msAgo).toISOString();
const H = 3_600_000;

const ITEMS: Handover["items"] = [
  { kind: "down", rank: 1, text: "Still open: Filler 1: Infeed jam", minutes: null, safety: false, source_kind: "incident", source_id: "inc-demo", href: "/incidents/inc-demo" },
  { kind: "safety", rank: 2, text: "Filler 1: Guard door open (Zone 2)", minutes: null, safety: true, source_kind: "alarm", source_id: "al-1", href: `/lines/${LINE}/live` },
  { kind: "loss", rank: 3, text: "Bottle jam: 30 min in 3 stops", minutes: 30, safety: false, source_kind: "stop", source_id: "st-1", href: `/lines/${LINE}/live` },
  { kind: "loss", rank: 4, text: "Label sensor: 12 min in 1 stop", minutes: 12, safety: false, source_kind: "stop", source_id: "st-2", href: `/lines/${LINE}/live` },
  { kind: "work_order", rank: 5, text: "Open work order on Filler 1: Replace infeed cam", minutes: null, safety: false, source_kind: "work_order", source_id: "wo-1", href: "/work-orders?wo=wo-1" },
  { kind: "fix", rank: 6, text: "Fixed Capper 2: Torque fault: Re-seated the chuck", minutes: null, safety: false, source_kind: "incident", source_id: "inc-2", href: "/incidents/inc-2" },
];

let state: Handover[] = [];

function seed(): Handover[] {
  const base = {
    line_id: LINE, rule: "Picked by fixed rules: anything still down, safety alarms first, the top 3 losses, open work orders and fixes. Each line links to its source. No AI wrote this.",
    numbers: { stop_count: 4, stop_minutes: 42 }, items: ITEMS, lead_note: null, voice_note: null,
  };
  return [{
    ...base, id: "ho-prev", href: `/lines/${LINE}/handover?id=ho-prev`, shift_name: "Night", start_at: iso(16 * H), end_at: iso(8 * H),
    status: "acknowledged", summary: "Shift Night: 4 unplanned stops, 42 min lost. 1 still down. Biggest loss: Bottle jam: 30 min in 3 stops.",
    signed_name: "Ana Lead", signed_at: iso(8 * H), acknowledged_name: "Ben Incoming", acknowledged_at: iso(7.8 * H),
    can_edit: false, can_sign: false, can_acknowledge: false,
  }];
}

export function mockHandovers(): Handover[] {
  if (state.length === 0) state = seed();
  return state;
}

export function mockBuild(shift_name: string, start_at: string, end_at: string): Handover {
  const list = mockHandovers();
  const hit = list.find((h) => h.start_at === start_at);
  if (hit) return hit;
  const h: Handover = {
    ...list[0], id: `ho-${list.length + 1}`, href: `/lines/${LINE}/handover?id=ho-${list.length + 1}`, shift_name, start_at, end_at,
    status: "draft", summary: `Shift ${shift_name}: 4 unplanned stops, 42 min lost. 1 still down. Biggest loss: Bottle jam: 30 min in 3 stops.`,
    signed_name: null, signed_at: null, acknowledged_name: null, acknowledged_at: null, can_edit: true, can_sign: true, can_acknowledge: false,
  };
  state = [h, ...list];
  return h;
}

export function mockChange(id: string, f: (h: Handover) => Handover): Handover {
  const next = f(mockHandovers().find((h) => h.id === id) ?? mockHandovers()[0]);
  state = state.map((h) => (h.id === id ? next : h));
  return next;
}

export function mockWaiting(now = Date.now()): HandoverWaiting[] {
  return mockHandovers().filter((h) => h.status === "signed" && h.signed_at).map((h) => {
    const m = Math.max(Math.floor((now - Date.parse(h.signed_at as string)) / 60_000), 0);
    return { id: h.id, href: h.href, shift_name: h.shift_name, signed_name: h.signed_name, signed_at: h.signed_at as string, minutes_waiting: m, overdue: m > 30 };
  });
}
