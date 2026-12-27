/** Sample carry data for the offline build (no API configured). Synthetic; the pages label it as sample data. */
import type { Answer, CarriedOver, Carry, CarryIn, CarryItem, HandoverKind, Repair, RepairState, SourceKind } from "./types";

const DAY = 86_400_000;
const day = (ago: number) => new Date(Date.now() - ago * DAY).toISOString();
const carried = (count: number, ago: number, shift: string): CarryItem["carried"] => ({
  count, unit: "shifts", since: day(ago).slice(0, 10), since_shift: shift, text: "",
});

let repairs: Repair[] = [{
  id: "repair-sample-1", source_kind: "ticket", source_id: "ticket-sample-1", answer: "temporary",
  what: "Cable tie holds the infeed sensor", machine_name: "Filler 1", href: "/tickets", answered_name: "Sample Ana",
  answered_at: day(9), carried: carried(27, 9, "Night"),
}];
const answers = new Map<string, Answer>();
const kept = new Map<string, { safety?: CarryIn["safety"]; picks: Carry["picks"] }>();
const signedViews = new Map<string, Carry>();

const temporaryItems = (): CarryItem[] => repairs.filter((r) => !r.closed_at).map((r) => ({
  ref: `repair:${r.source_id}`, kind: "repair", text: r.what, machine_name: r.machine_name, href: r.href, safety: false,
  stops_line: false, carried: r.carried ?? carried(1, 0, "Late"), repair_id: r.id,
}));

const OPEN: CarryItem[] = [
  { ref: "incident:inc-demo", kind: "incident", text: "Infeed jam", machine_name: "Filler 1", href: "/incidents/inc-demo", safety: false, stops_line: true, carried: carried(4, 1, "Night") },
  { ref: "action:act-demo", kind: "action", text: "Fit the new guard hinge", machine_name: "Capper 2", href: "/incidents", safety: true, stops_line: false, carried: carried(7, 2, "Early") },
];

function build(kind: HandoverKind, id: string, signed: boolean): Carry {
  const k = kept.get(`${kind}:${id}`);
  const safety = k?.safety;
  const open = OPEN;
  return {
    kind, handover_id: id, line_id: "line-a1", signed, recorded: true, can_edit: !signed,
    safety: { answered: !!safety, none: !!safety?.none, note: safety?.note ?? null, items: open.filter((i) => i.safety) },
    picks: k?.picks ?? [], suggestions: [{ ref: "action:act-demo", why: "safety" }, { ref: "incident:inc-demo", why: "stops" }],
    rule: "Suggested by a fixed rule: safety first, then what stops the line, then what is due. Oldest first. At most three.",
    temporary: temporaryItems(), open,
    repairs: [{ source_kind: "incident", source_id: "inc-2", text: "Re-seated the chuck", machine_name: "Capper 2", href: "/incidents/inc-2", answer: answers.get("incident:inc-2") ?? null }],
    text: "",
  };
}

export function mockCarry(kind: HandoverKind, id: string, signed: boolean): Carry {
  const key = `${kind}:${id}`;
  if (!signed) return build(kind, id, false);
  if (!signedViews.has(key)) signedViews.set(key, build(kind, id, true));
  return signedViews.get(key)!;
}

export function mockPut(kind: HandoverKind, id: string, body: CarryIn): Carry {
  const key = `${kind}:${id}`;
  const k = kept.get(key) ?? { picks: [] };
  const all = [...temporaryItems(), ...OPEN];
  if (body.safety) k.safety = body.safety;
  if (body.picks) {
    k.picks = body.picks.map((p) => {
      const i = all.find((x) => x.ref === p.ref);
      return { ref: p.ref, who: p.who, text: i ? `${i.machine_name}: ${i.text}` : p.ref };
    });
  }
  kept.set(key, k);
  return build(kind, id, false);
}

export function mockState(kind: SourceKind, id: string): RepairState {
  const repair = repairs.find((r) => r.source_kind === kind && r.source_id === id);
  return { answer: answers.get(`${kind}:${id}`) ?? repair?.answer ?? null, repair: repair ?? null };
}

export function mockAnswer(kind: SourceKind, id: string, answer: Answer, name: string): RepairState {
  answers.set(`${kind}:${id}`, answer);
  if (answer === "temporary" && !repairs.some((r) => r.source_id === id)) {
    repairs = [...repairs, { id: `repair-${id}`, source_kind: kind, source_id: id, answer, what: "Re-seated the chuck",
      machine_name: "Capper 2", href: `/${kind}s/${id}`, answered_name: name, answered_at: new Date().toISOString(), carried: carried(1, 0, "Late") }];
  }
  return mockState(kind, id);
}

export function mockClose(id: string, how: "replaced" | "accepted", reason: string, name: string): Repair {
  repairs = repairs.map((r) => (r.id === id ? { ...r, closed_how: how, closed_reason: reason, closed_name: name, closed_at: new Date().toISOString() } : r));
  return repairs.find((r) => r.id === id)!;
}

export const mockOpenRepairs = (): Repair[] => repairs.filter((r) => !r.closed_at);
export const mockCarriedOver = (): CarriedOver => ({
  temporary: mockOpenRepairs().filter((r) => Date.now() - Date.parse(r.answered_at) > 7 * DAY), open: OPEN.filter((i) => i.carried.count > 5), calendar: true,
});
