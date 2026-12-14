/** Plant go-live checklist (brief 207): fixed rules turn counted facts into ten items, each done, partly done or
 *  to do, with what is missing and one button to go there. No AI decides anything here. Pure and unit-tested. */
import type { Checklist, ChecklistItem, GoLiveFacts, ItemStatus, PilotHealthRow, Trust } from "./checklist-types";

/** Shifts of data before a number is called trusted. */
export const TRUST_SHIFTS = 5;
/** A pilot is quiet when no reading arrived for this many days. */
export const QUIET_DAYS = 2;
/** Machine record: at least this many of the 9 things for a class A machine. */
export const RECORD_MIN = 6;

const pl = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function status(done: boolean, partial: boolean): ItemStatus {
  return done ? "done" : partial ? "partial" : "todo";
}

function item(i: Omit<ChecklistItem, "missing"> & { missing: string }): ChecklistItem {
  return { ...i, missing: i.status === "done" ? null : i.missing };
}

export function trust(shifts: number, simulated = false): Trust {
  const sim = simulated ? " (simulated)" : "";
  if (shifts <= 0) return { level: "first", label: `No shift of data yet${sim}`, shifts: 0 };
  if (shifts === 1) return { level: "first", label: `First shift, not yet trusted${sim}`, shifts: 1 };
  if (shifts < TRUST_SHIFTS) return { level: "building", label: `${shifts} of ${TRUST_SHIFTS} shifts, not yet trusted${sim}`, shifts };
  return { level: "trusted", label: `${pl(shifts, "shift")} of data${sim}`, shifts };
}

export function buildChecklist(f: GoLiveFacts): Checklist {
  const line = f.line_id ? `/lines/${encodeURIComponent(f.line_id)}` : "/lines";
  const sim = f.data_simulated;
  const live = f.signals_live > 0;

  const items: ChecklistItem[] = [
    item({
      key: "plant_shifts", title: "Plant and shifts set",
      status: status(!!f.plant_name.trim() && f.shift_count > 0, !!f.plant_name.trim()),
      detail: f.shift_count > 0 ? `${f.plant_name}, ${pl(f.shift_count, "shift")}` : f.plant_name,
      missing: "No shift pattern yet. Without it a shift of data cannot be counted.",
      action: { label: "Set shifts", href: f.line_id ? `${line}/shift` : "/lines" }, simulated: false,
    }),
    item({
      key: "first_line", title: "First line added",
      status: status(f.lines_set_up > 0, f.lines_total > 0),
      detail: `${f.lines_set_up} of ${pl(f.lines_total, "line")} set up with stations`,
      missing: f.lines_total > 0 ? "A line exists but its stations and machines are not set up." : "No line yet.",
      action: { label: f.lines_total > 0 ? "Finish line setup" : "Add a line", href: f.lines_total > 0 && f.line_id ? `${line}/setup` : "/lines/new" },
      simulated: false,
    }),
    item({
      key: "machine_records", title: `Machine records, ${RECORD_MIN} of 9 for critical machines`,
      status: status(f.class_a_total > 0 && f.class_a_ready >= f.class_a_total, f.class_a_ready > 0),
      detail: `${f.class_a_ready} of ${pl(f.class_a_total, "critical (class A) machine")} have ${RECORD_MIN} of 9 or more`,
      missing: f.class_a_total === 0 ? "No machine is marked critical (class A) yet."
        : `${pl(f.class_a_total - f.class_a_ready, "critical machine")} still under ${RECORD_MIN} of 9.`,
      action: { label: "Fill machine records", href: f.line_id ? `${line}/equipment` : "/machines" }, simulated: false,
    }),
    item({
      key: "team_owners", title: "Team owners set",
      status: status(f.teams_total > 0 && f.class_a_total > 0 && f.class_a_with_owner >= f.class_a_total, f.teams_total > 0 || f.class_a_with_owner > 0),
      detail: `${pl(f.teams_total, "team")}, ${f.class_a_with_owner} of ${pl(f.class_a_total, "critical machine")} with an owner`,
      missing: f.teams_total === 0 ? "No team yet, so a ticket has nobody to be routed to."
        : f.class_a_total === 0 ? "No critical machine to give an owner."
          : `${pl(f.class_a_total - f.class_a_with_owner, "critical machine")} without an owner.`,
      action: { label: "Set team owners", href: "/tickets/teams" }, simulated: false,
    }),
    item({
      key: "data_connected", title: "Data connected and mapped, with live values",
      status: status(f.connections_mapped > 0 && f.signals_mapped > 0 && live, f.connections_mapped > 0 || f.signals_mapped > 0),
      detail: `${pl(f.connections_mapped, "connection")} mapped, ${pl(f.signals_mapped, "signal")}, ${f.signals_live} with a live value`,
      missing: f.connections_mapped === 0 ? "Nothing connected yet. Connect read-only with plant IT."
        : f.signals_mapped === 0 ? "Connected, but no signal is mapped to a machine."
          : "Mapped, but no signal has sent a value yet.",
      action: { label: "Connect data", href: f.line_id ? `${line}/data` : "/lines" }, simulated: sim && live,
    }),
    item({
      key: "shift_of_data", title: "One shift of data in",
      status: status(f.shifts_with_data >= 1, false),
      detail: `${pl(f.shifts_with_data, "shift")} with readings`,
      missing: "No full shift of readings stored yet. Wait for one shift to finish.",
      action: { label: "Open live data", href: f.line_id ? `${line}/live` : "/lines" }, simulated: sim && f.shifts_with_data > 0,
    }),
    item({
      key: "first_downtime", title: "First downtime number computed",
      status: status(f.first_downtime_minutes != null, false),
      detail: f.first_downtime_minutes != null ? `${f.first_downtime_minutes} min of downtime, ${trust(f.shifts_with_data, sim).label.toLowerCase()}` : "None yet",
      missing: "No downtime number yet. It appears once a shift of readings has been counted.",
      action: { label: "Check KPIs", href: f.line_id ? `${line}/kpi-check` : "/lines" }, simulated: sim && f.first_downtime_minutes != null,
    }),
    item({
      key: "first_ticket", title: "First ticket routed and accepted",
      status: status(f.tickets_routed > 0 && f.tickets_accepted > 0, f.tickets_routed > 0),
      detail: `${f.tickets_routed} routed, ${f.tickets_accepted} accepted`,
      missing: f.tickets_routed === 0 ? "No ticket yet. Raise one for a real stop." : "A ticket was routed but nobody has accepted it.",
      action: { label: f.tickets_routed === 0 ? "Raise a ticket" : "Open tickets", href: f.tickets_routed === 0 ? "/tickets/new" : "/tickets" }, simulated: false,
    }),
    item({
      key: "line_book", title: "Line book key facts filled",
      status: status(f.book_owner_set && f.book_bottleneck_set && f.book_has_fault_codes_or_docs,
        f.book_owner_set || f.book_bottleneck_set || f.book_has_fault_codes_or_docs),
      detail: `${[f.book_owner_set, f.book_bottleneck_set, f.book_has_fault_codes_or_docs].filter(Boolean).length} of 3: line owner, bottleneck, fault codes or documents`,
      missing: [!f.book_owner_set && "a line owner", !f.book_bottleneck_set && "the bottleneck station", !f.book_has_fault_codes_or_docs && "fault codes or documents"]
        .filter(Boolean).join(", ").replace(/^/, "Missing: ") + ".",
      action: { label: "Open the line book", href: f.line_id ? `${line}/hub` : "/lines" }, simulated: false,
    }),
    item({
      key: "people_invited", title: "People invited with roles",
      status: status(f.people_invited >= 2 && f.roles_in_use >= 2, f.people_invited > 0),
      detail: `${pl(f.people_invited, "person", "people")}, ${pl(f.roles_in_use, "role")} in use`,
      missing: f.people_invited < 2 ? "Invite at least two people besides yourself." : "Everyone has the same role. Give the line owner and maintenance their own.",
      action: { label: "Invite people", href: "/settings/team" }, simulated: false,
    }),
  ];

  const done = items.filter((i) => i.status === "done").length;
  const allDone = done === items.length;
  return {
    items, done, total: items.length, allDone, live: allDone && !sim,
    trust: trust(f.shifts_with_data, sim), next: items.find((i) => i.status !== "done") ?? null,
  };
}

/** Pilot health (admin): a pilot is quiet when readings stopped, or none ever came after the first day. */
export function quietReason(daysSinceData: number | null, plantAgeDays: number): string | null {
  if (daysSinceData == null) return plantAgeDays >= 1 ? "No data has ever arrived" : null;
  return daysSinceData >= QUIET_DAYS ? `No data for ${pl(daysSinceData, "day")}` : null;
}

export function sortPilots(rows: PilotHealthRow[]): PilotHealthRow[] {
  return [...rows].sort((a, b) => Number(b.quiet) - Number(a.quiet) || (b.days_since_data ?? 999) - (a.days_since_data ?? 999) || a.plant.localeCompare(b.plant));
}
