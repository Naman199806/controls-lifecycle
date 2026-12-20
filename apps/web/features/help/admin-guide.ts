/**
 * Brief 288: the admin guide, written once. Setup > "Set up a plant" shows it in the app; `docs/guides/admin.md` is
 * generated from it by `npm run guide` (a unit test fails when the two differ). Each step names the page it happens
 * on, and the screenshot a Playwright script takes of that page (`docs/guides/img/<id>.png`).
 */
export interface GuideStep { id: string; title: string; why: string; href: string; page: string; doThis: string[]; check: string }

export const ADMIN_GUIDE_TITLE = "Set up a plant from zero";
export const ADMIN_GUIDE_INTRO =
  "This guide takes an admin from an empty account to a plant that shows real numbers and sends its first report. " +
  "It reads from your plant and never writes to a controller, MES or CMMS. Screens show sample data.";

export const ADMIN_GUIDE: GuideStep[] = [
  { id: "plant", title: "1. Create the plant", why: "Everything hangs off the plant: its lines, people and numbers.", href: "/plants", page: "Plants",
    doThis: ["Open Plants and choose Add plant.", "Enter the plant's name and time zone.", "Save; the plant appears in the list."],
    check: "The plant is in the list and opens." },
  { id: "lines", title: "2. Add the lines", why: "A line is where stops, work and numbers are counted.", href: "/lines", page: "Plants and lines",
    doThis: ["Open the plant and choose Add line.", "Name it as the floor does.", "Add its machines, or bring them in with Add data (step 4)."],
    check: "Each line opens and lists its machines." },
  { id: "people", title: "3. Invite people and set departments", why: "People see the pages their department and level need.", href: "/settings/team", page: "Settings: Team",
    doThis: ["Open Settings, then Team, and choose Invite.", "Enter each email and pick a role.", "Open Org to import the org chart or add departments and reporting lines."],
    check: "Everyone invited shows with a department and a manager." },
  { id: "permissions", title: "4. Check permissions", why: "Only admins change who can do what; every change is logged.", href: "/settings/permissions", page: "Settings: Permissions",
    doThis: ["Open Permissions and pick a page.", "Read which departments and levels can open it.", "Use Page access to widen a page; the change is written to the audit trail."],
    check: "A test user in each department opens only what you expect." },
  { id: "data", title: "5. Bring in your data", why: "Machines, devices and history make the numbers real.", href: "/add-data", page: "Add data",
    doThis: ["Open Add data and choose what you have: a controller file, a list or an export.", "Upload it and check the preview.", "Confirm; nothing is written to your plant."],
    check: "The line shows its machines and no coverage warning you did not expect." },
  { id: "connections", title: "6. Connect live data", why: "A live connection keeps the numbers current without uploads.", href: "/settings/integrations/connections", page: "Settings: Live connections",
    doThis: ["Open Live connections and choose Add.", "Pick OPC UA, MQTT or a historian, and enter its address.", "Test it; the connection only reads."],
    check: "The connection shows a recent data time." },
  { id: "go-live", title: "7. Go live", why: "The go-live list shows what is left before the first real downtime number.", href: "/go-live", page: "Go live",
    doThis: ["Open Go live and read the checklist.", "Work each open step from the top.", "Open Pilot ready for what a pilot still needs."],
    check: "Every step is done and the first downtime number is shown." },
  { id: "reports", title: "8. Send the first report", why: "A scheduled report is how managers see the plant without opening the app.", href: "/reports/schedules", page: "Reports: Schedules",
    doThis: ["Open Reports and check the numbers and any coverage warning.", "Open Schedules and pick the report, who gets it and when.", "Save; the first one goes at the next time."],
    check: "The schedule is listed and the recipients are right." },
];

/** The guide as Markdown: what `docs/guides/admin.md` contains. */
export function adminGuideMarkdown(): string {
  const out = [`# ${ADMIN_GUIDE_TITLE}`, "", "<!-- Generated from apps/web/features/help/admin-guide.ts by `npm run guide`. Edit that file, not this one. -->", "", ADMIN_GUIDE_INTRO, ""];
  for (const s of ADMIN_GUIDE) {
    out.push(`## ${s.title}`, "", s.why, "", `Page: ${s.page} (in the app at \`${s.href}\`)`, "");
    s.doThis.forEach((d, i) => out.push(`${i + 1}. ${d}`));
    out.push("", `![${s.page}](img/${s.id}.png)`, "", `Check: ${s.check}`, "");
  }
  return out.join("\n");
}
