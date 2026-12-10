/** Synthetic LOIs for offline mode and tests (brief 135). Fictional plants and people; no customer data. */
import { deckLine } from "./logic";
import type { Loi, LoiEmail, LoiIn, LoiOptions, LoiStatus, LoiSummary } from "./types";

export const MOCK_OPTIONS: LoiOptions = {
  criteria: [
    { key: "time_to_fix", label: "Time to fix a stop", sentence: "Time to fix a stop falls by at least {target}%", unit: "%", max_target: 100 },
    { key: "repeat_stops", label: "Repeat stops", sentence: "Repeat stops on the line fall by at least {target}%", unit: "%", max_target: 100 },
    { key: "discontinued_parts", label: "Discontinued parts found", sentence: "At least {target} discontinued parts found on the line", unit: "parts", max_target: 10000 },
    { key: "oee_change", label: "OEE change", sentence: "OEE on the line rises by at least {target} points", unit: "points", max_target: 100 },
  ],
  published_price: 6000,
  currency: "USD",
  pilot_days: 30,
  remind_after_days: 7,
  link_days: 60,
  footer: "Non-binding letter of intent. Not a contract. Review with your counsel.",
};

const NOW = Date.parse("2026-12-09T15:00:00Z");
const DAY = 86_400_000;
const iso = (ms: number) => new Date(ms).toISOString();

function base(i: number, over: Partial<Loi>): Loi {
  return {
    id: `0193a1b2-0000-7000-8000-00000000000${i}`, plant_name: "", contact_name: "", contact_title: null,
    contact_email: "", line_name: "", pilot_start: "2027-01-11", pilot_days: 30,
    success_criteria: [{ key: "time_to_fix", target: 20 }, { key: "discontinued_parts", target: 5 }],
    price_after_pilot: 6000, currency: "USD", status: "draft", sent_at: null, signed_on: null, decided_at: null,
    signed_file_ref: null, notes: null, link: null, link_expires_at: null, days_since_sent: null, needs_reminder: false,
    created_at: iso(NOW - 20 * DAY), updated_at: iso(NOW - DAY), ...over,
  };
}

const sent = (days: number) => ({ sent_at: iso(NOW - days * DAY), days_since_sent: days, needs_reminder: days >= 7,
  link: "/public/loi/sample", link_expires_at: iso(NOW + (60 - days) * DAY) });

const SEED: Loi[] = [
  base(1, { plant_name: "Northfield Bottling, Plant 2", contact_name: "Dana Ruiz", contact_title: "Plant manager",
    contact_email: "dana.ruiz@northfield.example", line_name: "Filler line 3", status: "sent", ...sent(9),
    notes: "Asked their counsel to read it" }),
  base(2, { plant_name: "Lakeside Packaging", contact_name: "Chris Okafor", contact_title: "Engineering manager",
    contact_email: "c.okafor@lakeside.example", line_name: "Cartoner 1", status: "sent", ...sent(3),
    success_criteria: [{ key: "repeat_stops", target: 15 }, { key: "oee_change", target: 2.5 }] }),
  base(3, { plant_name: "Ridge Metal Stamping", contact_name: "Pat Lindqvist", contact_title: "Maintenance lead",
    contact_email: "pat@ridgemetal.example", line_name: "Press line A", status: "draft", success_criteria: [] }),
  base(4, { plant_name: "Harbor Foods, Plant 1", contact_name: "Morgan Diaz", contact_title: "Plant manager",
    contact_email: "mdiaz@harborfoods.example", line_name: "Bakery line 2", status: "signed", ...sent(21),
    needs_reminder: false, signed_on: "2026-12-02", decided_at: iso(NOW - 7 * DAY), signed_file_ref: "Drive: LOIs/Harbor-Foods-signed.pdf" }),
  base(5, { plant_name: "Summit Plastics", contact_name: "Lee Moreau", contact_title: "Operations director",
    contact_email: "lee@summitplastics.example", line_name: "Molding cell 4", status: "signed", ...sent(30),
    needs_reminder: false, signed_on: "2026-11-20", decided_at: iso(NOW - 19 * DAY), signed_file_ref: "Drive: LOIs/Summit-signed.pdf" }),
  base(6, { plant_name: "Valley Paper Mill", contact_name: "Sam Patel", contact_title: null,
    contact_email: "spatel@valleypaper.example", line_name: "Winder 2", status: "declined", ...sent(25),
    needs_reminder: false, link: null, decided_at: iso(NOW - 10 * DAY), notes: "Budget frozen until Q3" }),
];

let rows: Loi[] | null = null;
const all = () => (rows ??= SEED.map((r) => ({ ...r, success_criteria: r.success_criteria.map((c) => ({ ...c })) })));

export function mockLois(): Loi[] {
  return all().map((r) => ({ ...r }));
}

export function mockSummary(): LoiSummary {
  const counts = { draft: 0, sent: 0, signed: 0, declined: 0, expired: 0 } as Record<LoiStatus, number>;
  for (const r of all()) counts[r.status] += 1;
  return { counts, signed: counts.signed, deck_line: deckLine(counts.signed), remind_after_days: 7,
    reminders: all().filter((r) => r.needs_reminder).map((r) => ({ ...r })) };
}

function find(id: string): Loi {
  const r = all().find((x) => x.id === id);
  if (!r) throw new Error("Letter not found");
  return r;
}

export function mockCreate(x: LoiIn): Loi {
  const r = base(0, { ...x, id: `mock-${all().length + 1}-${Date.now().toString(16)}`, created_at: iso(NOW), updated_at: iso(NOW) });
  all().push(r);
  return { ...r };
}

export function mockUpdate(id: string, patch: Partial<Loi>): Loi {
  Object.assign(find(id), patch, { updated_at: iso(NOW) });
  return { ...find(id) };
}

export function mockEmail(l: Loi): LoiEmail {
  const link = `https://api.example.test${l.link ?? "/public/loi/sample"}`;
  const first = l.contact_name.split(" ")[0];
  return {
    to: l.contact_email, subject: `Letter of intent: Racklore pilot at ${l.plant_name}`, link,
    attachment: `LOI-${l.plant_name.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "")}.pdf`,
    body: `Hi ${first},\n\nThank you for the call. As promised, here is a short, non-binding letter of intent for a free ` +
      `30-day pilot of Racklore on ${l.line_name}.\n\nYou can read it and download the PDF or Word file here:\n${link}\n\n` +
      "It is one page and not a contract. Please review it with your counsel.\n\nBest regards,\nFounder",
  };
}

export function mockSend(id: string): Loi {
  return mockUpdate(id, { status: "sent", ...sent(0) });
}
