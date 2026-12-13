/**
 * Brief 191: help written for each page. Plain words, no model: `purpose` is one sentence, `steps` the three moves for
 * the main job, `terms` keys into lib/glossary.ts (brief 174). The 20 most used pages carry all three; every other
 * page shows its one-line purpose from components/shell/page-purpose.ts. Longest route prefix wins.
 */
import { purposeFor } from "../../components/shell/page-purpose";
import type { GlossaryKey } from "../../lib/glossary";
import type { SearchItem } from "../search/rank";

export interface HelpPage {
  route: string;
  title: string;
  purpose: string;
  steps?: [string, string, string];
  terms?: GlossaryKey[];
}

export const HELP_PAGES: HelpPage[] = [
  { route: "/", title: "Home", purpose: "Today's answer for your role: what needs you now and how the line is doing.",
    steps: ["Read the top card: it names the one thing to do first.", "Open the item it points to.", "Come back here to see what changed."], terms: ["oee", "availability"] },
  { route: "/lines", title: "Plants and lines", purpose: "Pick your plant or line to see its status, work and losses.",
    steps: ["Choose your plant, then your line.", "Read the status and the biggest loss at the top.", "Open a tab for work, stops or the setup."], terms: ["oee", "mttr", "repeat_stop"] },
  { route: "/machines", title: "Machines", purpose: "Every machine with its history, parts, faults and manuals.",
    steps: ["Search or pick a machine.", "Open its history to see past stops and fixes.", "Use Troubleshoot when a fault code shows."], terms: ["mtbf", "mttr"] },
  { route: "/floor", title: "Floor view", purpose: "Your machines laid out as the floor looks, with the status of each.",
    steps: ["Find the machine on the layout.", "Tap it to see what it is doing now.", "Open it for history and open work."], terms: ["availability"] },
  { route: "/walkdown", title: "Walkdown", purpose: "Record what you see on the floor, machine by machine.",
    steps: ["Start a walkdown for your line.", "For each machine, mark it fine or add a note.", "Finish to send the notes for review."], terms: ["near_miss"] },
  { route: "/work-orders", title: "Work orders", purpose: "Planned and open maintenance work in one list.",
    steps: ["Filter by line, status or who it is for.", "Open a work order to see the machine and history.", "Close it with what was done."], terms: ["planned_stop"] },
  { route: "/incidents", title: "Incidents", purpose: "Every stop and what was done about it.",
    steps: ["Scan the list, newest first.", "Open a stop to see its fault and timeline.", "Add the fix so the next person finds it."], terms: ["mttr", "repeat_stop"] },
  { route: "/my-work", title: "My work", purpose: "Your own jobs for this shift, in the order to do them.",
    steps: ["Start with the first job on the list.", "Open it for the machine, parts and last fix.", "Mark it done when finished."], terms: ["planned_stop"] },
  { route: "/capture", title: "Capture a fix", purpose: "Write the fix down while it is fresh so the next person finds it.",
    steps: ["Pick the machine and the fault.", "Say or type what you did, in your own words.", "Save: it is reviewed before others see it."], terms: ["mttr"] },
  { route: "/review", title: "Review", purpose: "Suggestions waiting for a person to approve or send back.",
    steps: ["Open the oldest suggestion.", "Check it against what you know.", "Approve it or send it back with a reason."] },
  { route: "/alerts", title: "Alerts", purpose: "What needs someone now, newest first.",
    steps: ["Read the top alert.", "Open it to see the machine and cause.", "Acknowledge it or hand it to someone."], terms: ["repeat_stop"] },
  { route: "/reports", title: "Reports", purpose: "Numbers and the story behind them, ready to share.",
    steps: ["Choose the period and the line.", "Check the numbers and any coverage warning.", "Share or print the report."], terms: ["oee", "baseline", "recovered", "coverage_warning"] },
  { route: "/select", title: "Find a part", purpose: "Find a part and check what fits, with the source for every answer.",
    steps: ["Type the catalog number or what the part does.", "Read the answer and its cited source.", "Open a part to see where it is used and in stock."] },
  { route: "/spares", title: "Spares", purpose: "What is on the shelf and which parts are at risk.",
    steps: ["Look at the at-risk list first.", "Open a part to see stock and where it is used.", "Start a quote for what is short."] },
  { route: "/installed-base", title: "Installed base", purpose: "Every installed device and where it is in its lifecycle.",
    steps: ["Filter by line or lifecycle status.", "Open a device to see where it is used.", "Plan a replacement for end-of-life ones."] },
  { route: "/sourcing", title: "Sourcing", purpose: "Quotes and suppliers for the parts you need to buy.",
    steps: ["Pick the part to buy.", "Compare quotes and lead times.", "Send the request from your own mail."] },
  { route: "/add-data", title: "Add data", purpose: "Bring in files and tables from your plant.",
    steps: ["Choose what you have: a controller file, a list or a export.", "Upload it and check the preview.", "Confirm to add it; nothing is written to your plant."], terms: ["coverage_warning"] },
  { route: "/settings", title: "Settings", purpose: "Team, company and connection settings.",
    steps: ["Pick a section on the left.", "Change the setting.", "Save; it applies to everyone on your team."] },
  { route: "/hmi", title: "HMI", purpose: "Lineside screens for operators and technicians.",
    steps: ["Pick the machine.", "Open its screen.", "Tap an alarm to see what it means and what to do."] },
  { route: "/voice", title: "Voice notes", purpose: "Spoken notes from the floor, turned into text to review.",
    steps: ["Press record and speak.", "Read the text it made and fix any word.", "Save it to the machine or the shift."] },
];

const BY_ROUTE = new Map(HELP_PAGES.map((p) => [p.route, p]));

const clean = (p: string | null | undefined) => (p ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** Help for a path: a written page, or just the one-line purpose, or null on pages with no help (sign-in and the like). */
export function helpFor(pathname: string | null | undefined): HelpPage | null {
  const path = clean(pathname);
  if (path === "/") return BY_ROUTE.get("/")!;
  let best: HelpPage | null = null;
  for (const p of HELP_PAGES) {
    if (p.route !== "/" && (path === p.route || path.startsWith(`${p.route}/`)) && (!best || p.route.length > best.route.length)) best = p;
  }
  if (best) return best;
  const purpose = purposeFor(path);
  if (!purpose) return null;
  const title = path.split("/")[1].replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
  return { route: `/${path.split("/")[1]}`, title, purpose };
}

/** Support address from config (NEXT_PUBLIC_SUPPORT_EMAIL, set per deployment). */
export const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "support@racklore.com";

/** A plain mailto: the person's own mail app opens with the page named; nothing is sent from here. */
export function supportMailto(title: string, path: string): string {
  return `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent(`Help with ${title}`)}&body=${encodeURIComponent(`I am stuck on ${path}.\n\nWhat I was trying to do:\n`)}`;
}

/** Help results for Ctrl K: one per written page. Opening one goes to the page with its help panel open. */
export function helpSearchItems(): SearchItem[] {
  return HELP_PAGES.map((p) => ({
    kind: "help" as const, label: `Help: ${p.title}`, sublabel: p.purpose,
    href: `${p.route}?help=1`, keywords: ["help", "stuck", "how do i", "what is", p.title, ...(p.terms ?? [])],
  }));
}
