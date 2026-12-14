/** Synthetic demo tickets (offline only). Nothing here is customer data; files are labelled sample. */
import { applyChange, dayOf, withFollowers } from "./logic";
import type { Activity, Attachment, Person, Priority, Ticket, TicketKind, TicketStatus } from "./types";
import type { Notice } from "./logic";

export const ME: Person = { id: "me", name: "You" };
export const TEAM: Person[] = [
  { id: "u-maria", name: "Maria Gomez" }, { id: "u-dev", name: "Dev Patel" }, { id: "u-sam", name: "Sam Okafor" },
];
export const BOSS: Person = { id: "u-lead", name: "Priya Raman" };
/** Everyone a ticket can be given to or @mentioned: the crew, the lead and me. */
/** Brief 200: people on the other teams (controls, quality, rework). */
export const CREW: Person[] = [{ id: "u-ravi", name: "Ravi Menon" }, { id: "u-lena", name: "Lena Fischer" }, { id: "u-tom", name: "Tom Hughes" }];
export const PEOPLE: Person[] = [ME, BOSS, ...TEAM, ...CREW];

/** Who owns what in the demo plant, so a new ticket starts with the machine owner, else the line owner. */
export const DEMO_MACHINE_OWNERS: Record<string, Person> = { "mach-filler": TEAM[1], "mach-press": TEAM[0] };
export const DEMO_LINE_OWNERS: Record<string, Person> = { "line-a1": BOSS, "line-a2": BOSS, "line-a4": BOSS };

const L1: [string, string] = ["line-a1", "Filler line 1"];
const L2: [string, string] = ["line-a2", "Packaging line 2"];
const L4: [string, string] = ["line-a4", "Utilities and tool crib"];

/** A small picture, clearly marked sample, so the attachment feature is visible without a real photo. */
function samplePicture(label: string, colour: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400" viewBox="0 0 640 400"><rect width="640" height="400" fill="${colour}"/>` +
    `<text x="320" y="190" font-family="sans-serif" font-size="32" text-anchor="middle" fill="#1f2937">${label}</text>` +
    `<text x="320" y="236" font-family="sans-serif" font-size="22" text-anchor="middle" fill="#374151">SAMPLE</text></svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export function seedTickets(now: Date): Ticket[] {
  const day = (offset: number) => { const d = new Date(now); d.setDate(d.getDate() + offset); return dayOf(d); };
  const ago = (h: number) => new Date(now.getTime() - h * 3_600_000).toISOString();
  const entry = (id: string, h: number, by: Person, text: string, extra: Partial<Activity> = {}): Activity => ({ id, at: ago(h), by, text, type: "system", ...extra });

  const mk = (n: number, title: string, mach: [string, string], line: [string, string], status: TicketStatus, priority: Priority,
    assignees: Person[], owner: Person, due: number | null, hours: number, extra: Partial<Ticket> = {}, kind: TicketKind = "work_order"): Ticket => withFollowers({
    id: `seed-${n}`, number: `#${1000 + n}`, title, description: "", kind, machine_id: mach[0], machine_name: mach[1], line_id: line[0], line_name: line[1],
    status, priority, assignees, assignee: assignees[0] ?? null, owner, team: "", labels: [], due_on: due === null ? null : day(due),
    created_at: ago(hours), created_by: BOSS, updated_at: ago(hours), source: { kind: "manual", id: null, label: "Created here", href: null },
    fault_code: null, stop_minutes: null, cause: null, cause_source: null, restricted: false, attachments: [], links: [],
    wait_reason: null, close_reason: null, duplicate_of: null, followers: [], project: null, parts_note: "",
    activity: [entry(`seed-${n}-a`, hours, BOSS, "Created", { type: "created" })], ...extra,
  });

  const [maria, dev, sam] = TEAM;
  const photo: Attachment = { id: "seed-att-1", name: "capper-torque-screen.png", mime: "image/png", size: 48_200, at: ago(5), by: dev, preview: samplePicture("Capper torque screen", "#e5e7eb"), sample: true };
  const plc: Attachment = { id: "seed-att-2", name: "plc-online-edit-note.pdf", mime: "application/pdf", size: 182_400, at: ago(4), by: maria, preview: null, sample: true };
  const waiting = mk(4, "Case wrapper film splice sensor misreads", ["mach-wrap", "Case wrapper"], L2, "waiting", "normal", [sam], BOSS, -1, 140, { wait_reason: "parts", labels: ["PM"] });

  const list: Ticket[] = [
    mk(1, "Replace worn encoder cable on cap press", ["mach-press", "Cap press"], L1, "todo", "high", [ME], maria, -2, 96, { labels: ["recurring"], team: "Maintenance" }),
    mk(2, "Filler ethernet bridge drops link on night shift", ["mach-filler", "Filler PLC cell"], L1, "in_progress", "urgent", [ME, dev], dev, 0, 30, {
      fault_code: "COMMLOSS", team: "Controls", labels: ["safety"], description: "The bridge loses link for 2 to 4 minutes on nights.\n\n- Seen on 3 of the last 5 nights\n- Link light goes amber first",
      attachments: [photo, plc], links: [{ id: "seed-l1", kind: "caused_by", target: "alarm", ref: "COMMLOSS", label: "Alarm COMMLOSS", href: null }],
      activity: [
        entry("seed-2-a", 30, BOSS, "Created", { type: "created" }),
        entry("seed-2-b", 29, BOSS, "Assigned to Dev Patel, You (New → To do)", { type: "assign" }),
        entry("seed-2-c", 5, dev, "Comment", { type: "comment", note: "Looked at the **screen** on the capper side, see photo. Torque drifts after the bridge drops. @You can you check the panel?", attachment_ids: ["seed-att-1"] }),
        entry("seed-2-d", 4, maria, "Comment", { type: "comment", note: "PLC online edit note attached. Same pattern as #1004.", attachment_ids: ["seed-att-2"] }),
        entry("seed-2-e", 3, dev, "Status: To do → In progress", { type: "status" }),
      ],
    }),
    mk(3, "Palletizer gripper pad wear check", ["mach-robot", "Palletizing robot"], L1, "new", "normal", [], BOSS, 3, 20, { labels: ["PM"] }),
    waiting,
    mk(5, "Air compressor oil carry-over inspection", ["mach-air", "Main air compressor"], L4, "new", "low", [], BOSS, null, 12),
    mk(6, "Cap press guard interlock re-test", ["mach-press", "Cap press"], L1, "done", "normal", [maria], maria, -5, 200, {
      close_reason: "fixed", activity: [entry("seed-6-a", 200, BOSS, "Created", { type: "created" }), entry("seed-6-b", 100, maria, "Status: In progress → Done", { type: "status", note: "Closed: fixed" })],
    }),
    mk(7, "Case wrapper jam clearing on infeed", ["mach-wrap", "Case wrapper"], L2, "todo", "high", [dev], BOSS, 0, 6),
    mk(8, "Check filler line HMI touch calibration", ["mach-filler", "Filler PLC cell"], L1, "new", "low", [], dev, -3, 70),
    mk(9, "Label misprint on lot 2231: hold the pallets", ["mach-wrap", "Case wrapper"], L2, "in_progress", "high", [sam], BOSS, 1, 8, {
      labels: ["changeover"], team: "Quality", description: "Date code is blurred on about one in forty labels. Pallets 12 to 14 are on hold.",
    }, "quality_hold"),
    mk(10, "Rework 36 cases of lot 2229", ["mach-wrap", "Case wrapper"], L2, "todo", "normal", [maria], BOSS, 2, 18, {
      links: [{ id: "seed-l2", kind: "caused_by", target: "ticket", ref: "seed-9", label: "#1009", href: "/tickets/seed-9" }],
    }, "rework"),
    mk(11, "Safety incident follow-up (restricted)", ["mach-press", "Cap press"], L1, "in_progress", "high", [], ME, 4, 50, { restricted: true, labels: ["safety"] }, "follow_up"),
    mk(12, "Restricted: HR matter on night shift", ["mach-filler", "Filler PLC cell"], L1, "in_progress", "normal", [], BOSS, null, 70, { restricted: true }, "follow_up"),
  ];
  // The dependency between #1004 and #1002 shows on both ends.
  const idx = list.findIndex((t) => t.id === "seed-4");
  list[idx] = { ...waiting, links: [{ id: "seed-l3", kind: "blocks", target: "ticket", ref: "seed-2", label: "#1002", href: "/tickets/seed-2" }] };
  return list.map((t) => (t.id === "seed-9" ? applyChange(t, { kind: "comment", text: "Hold tags are on pallets 12 to 14. @Sam Okafor is checking the printer ribbon." }, BOSS, ago(7), "seed-9-c", PEOPLE) : t));
}

export function seedNotices(now: Date): Notice[] {
  const ago = (h: number) => new Date(now.getTime() - h * 3_600_000).toISOString();
  return [
    { id: "seed-n1", ticket_id: "seed-2", number: "#1002", title: "Filler ethernet bridge drops link on night shift", to: "me", at: ago(4), text: "Maria Gomez commented", read: false },
    { id: "seed-n2", ticket_id: "seed-2", number: "#1002", title: "Filler ethernet bridge drops link on night shift", to: "me", at: ago(3), text: "Status: To do → In progress", read: false },
  ];
}
