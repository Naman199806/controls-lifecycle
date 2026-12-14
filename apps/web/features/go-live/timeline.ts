/** Day-one timeline (brief 207): the suggested schedule from "signed up" to the first real downtime number.
 *  Fixed text, no AI. The printable page hands the same blocks to the plant contact. */
export interface TimelineTask { text: string; href?: string; item?: string }
export interface TimelineBlock { id: string; when: string; title: string; who: string; goal: string; tasks: TimelineTask[] }

export const TIMELINE: TimelineBlock[] = [
  {
    id: "morning", when: "Morning", title: "Line and machines", who: "Controls engineer and the line owner",
    goal: "The line exists, with its stations, and the critical machines have a record a technician can use at 3 a.m.",
    tasks: [
      { text: "Set the plant name and shift pattern", item: "plant_shifts", href: "/lines" },
      { text: "Add the first line: stations, machines, which one is the bottleneck", item: "first_line", href: "/lines/new" },
      { text: "Mark the critical machines (class A) and fill their records to at least 6 of 9", item: "machine_records", href: "/machines" },
    ],
  },
  {
    id: "midday", when: "Midday", title: "Connect data, read-only", who: "Controls engineer with plant IT",
    goal: "Tags reach us, are mapped to machines and show live values. Nothing is ever written back to a PLC, MES or CMMS.",
    tasks: [
      { text: "Run the rehearsal first: one simulated shift on this line's own stations and tags", item: "data_connected", href: "/go-live#rehearsal" },
      { text: "Agree the read-only connection with plant IT (the IT review page lists what they check)", href: "/settings/plan" },
      { text: "Connect, map each signal to its machine, and confirm a live value on every one", item: "data_connected", href: "/lines" },
    ],
  },
  {
    id: "afternoon", when: "Afternoon", title: "Teams and the first shift", who: "Line owner, maintenance lead, shift leads",
    goal: "Every critical machine has an owner, people can sign in with the right role, and the first ticket is routed and accepted.",
    tasks: [
      { text: "Create the teams and set an owner and a backup for each critical machine", item: "team_owners", href: "/tickets/teams" },
      { text: "Invite the people, each with their role", item: "people_invited", href: "/settings/team" },
      { text: "Fill the line book's key facts: owner, bottleneck, fault codes or documents", item: "line_book", href: "/lines" },
      { text: "Run the first shift. Raise one ticket for a real stop and have the owner accept it", item: "first_ticket", href: "/tickets/new" },
    ],
  },
  {
    id: "next-day", when: "Next day", title: "Review the first numbers", who: "Line owner with the controls engineer",
    goal: "Look at the first downtime number together. It is one shift, so it is not yet trusted: check it against what the floor remembers.",
    tasks: [
      { text: "Open the first downtime number and compare it with the shift's own notes", item: "first_downtime", href: "/lines" },
      { text: "Fix any signal that looked wrong, then let four more shifts run before quoting a number outside the plant", item: "shift_of_data" },
    ],
  },
];

/** Print footer: what the plant contact must know. */
export const PLANT_PROMISES = [
  "Racklore only reads. It never writes to a PLC, MES or CMMS.",
  "Numbers from the first shift are marked as not yet trusted until five shifts of data are in.",
  "Anything simulated or sample is labelled as such, everywhere.",
];

export function taskCount(blocks: TimelineBlock[] = TIMELINE): number {
  return blocks.reduce((n, b) => n + b.tasks.length, 0);
}

/** Which checklist items the timeline covers: every one of the ten must appear somewhere, so nothing is forgotten. */
export function coveredItems(blocks: TimelineBlock[] = TIMELINE): string[] {
  return [...new Set(blocks.flatMap((b) => b.tasks.map((t) => t.item).filter((i): i is string => !!i)))];
}
