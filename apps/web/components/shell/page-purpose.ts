/**
 * Brief 178: one line on every page header saying what the page is for and who it is for. Pages that pass their own
 * `description` to PageHeader keep it; the others get this line, matched by route (longest prefix wins).
 * Pure data + matching, unit-tested in page-purpose.test.ts (every top-level app folder has a line).
 */
const PURPOSE: [prefix: string, line: string][] = [
  ["/welcome", "Your first 15 minutes: confirm your patch, do one real thing and see your numbers. For everyone."],
  ["/lines", "Plants and lines: pick your line, then see its status, work and losses. For line owners and managers."],
  ["/my-lines", "The lines you own, with what needs you first. For line owners."],
  ["/plant", "One plant from the top down: lines, departments, goals and people. For plant leadership and managers."],
  ["/company", "All plants side by side, with totals and where to help. For operations."],
  ["/team", "Your people's goals, KPIs, projects and 1:1 prep. For managers at every level."],
  ["/departments", "Each department's goals, KPIs and work. For department managers and plant leadership."],
  ["/people", "What one person contributed, from facts with sources. For that person, their managers and admins."],
  ["/team/one-pagers", "One page per person for a quarter or a year, listed by name or department. For managers."],
  ["/plants", "One plant and its lines side by side. For plant managers."],
  ["/machines", "A machine's history, parts, faults and manuals. For maintenance and line owners."],
  ["/floor", "The phone app for the floor, with my work, machine scan and new tickets that still work offline. For maintenance, quality and controls."],
  ["/walkdown", "Record what you see on the floor, machine by machine. For maintenance walking the line."],
  ["/work-orders", "Planned and open maintenance work in one list. For maintenance planners and technicians."],
  ["/book", "Contacts, settings, recipes and safety rules per line and machine; changes to how it runs are approved. For everyone in the plant."],
  ["/departments", "Each department's open work, ages and SLA breaches. For department leads and plant leadership."],
  ["/projects", "Plan work as boards, tables and timelines: a shutdown, a changeover, a CAPA, a line install. For engineers, line owners and plant managers."],
  ["/tickets", "Every problem as one ticket with owner, assignee, comments and files. For everyone in the plant."],
  ["/incidents", "Every stop and what was done about it. For maintenance and line owners."],
  ["/my-work", "Your own jobs for this shift. For maintenance technicians."],
  ["/capture", "Write down a fix while it is fresh so the next person finds it. For maintenance technicians."],
  ["/review", "Suggestions waiting for a person to approve or send back. For line owners and engineers."],
  ["/alerts", "Alerts that need someone, newest first. For line owners and maintenance."],
  ["/me/scorecard", "Your goals, KPIs, projects and overdue tickets, and what changed since last week. For everyone."],
  ["/goals", "Company goals split down to plants, departments, teams and people. For everyone in the plant."],
  ["/me", "Alerts sent to you, with your own quiet hours and limits. For anyone on call."],
  ["/reports", "Numbers and the story behind them, ready to share. For plant managers."],
  ["/select", "Find a part and check what fits, with the source for every answer. For maintenance and engineers."],
  ["/spares", "What is on the shelf and what is at risk. For maintenance and storeroom owners."],
  ["/installed-base", "Every device installed, with its lifecycle status. For engineers and plant managers."],
  ["/devices", "One installed device and where it is used. For engineers and maintenance."],
  ["/sourcing", "Quotes and suppliers for parts you need to buy. For buyers and engineers."],
  ["/add-data", "Bring in files and tables from your plant. For engineers and admins."],
  ["/upload", "Upload a controller or inventory file. For engineers and admins."],
  ["/import", "Import a list of assets. For engineers and admins."],
  ["/settings", "Team, company and connection settings. For owners and admins."],
  ["/admin", "Pilot and platform administration. For admins only."],
  ["/hmi", "Lineside screens for operators and technicians. For line owners and operators."],
  ["/voice", "Spoken notes from the floor, turned into text to review. For maintenance and line owners."],
  ["/use-cases", "Worked examples of what the app does. For anyone deciding where to start."],
  ["/roi", "A simple estimate of what fewer stops are worth. For plant managers."],
  ["/cad", "Brackets and fixtures made from a few inputs. For maintenance and engineers."],
  ["/migrate", "Move your history over from another system. For admins and engineers."],
  ["/workspace", "Handover and review items in one place. For line owners and shift leads."],
  ["/onboard", "Get your first line live. For owners setting up a pilot."],
  ["/go-live", "From signed up to the first real downtime number in a day. For controls engineers and line owners."],
  ["/it-review", "What IT needs to check before a pilot. For IT reviewers."],
];

const clean = (p: string | null | undefined) => (p ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** The one-line purpose for a path, or null for the home page and chrome-free pages. */
export function purposeFor(pathname: string | null | undefined): string | null {
  const path = clean(pathname);
  let best: [string, string] | null = null;
  for (const e of PURPOSE) {
    if ((path === e[0] || path.startsWith(`${e[0]}/`)) && (!best || e[0].length > best[0].length)) best = e;
  }
  return best ? best[1] : null;
}

export const PURPOSE_PREFIXES = PURPOSE.map((e) => e[0]);
