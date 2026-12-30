/** Brief 288: help for getting data in, setting a plant up and running the pilot. */
import { page, task, type HelpPage } from "../types";

export const SETUP_PAGES: HelpPage[] = [
  page("/add-data", "Add data", "Bring in files and tables from your plant.", [
    task("Add a file", "Choose what you have: a controller file, a list or an export.", "Upload it and check the preview.", "Confirm to add it; nothing is written to your plant."),
    task("Check what you added", "Open Checks.", "Read what was found.", "Fix anything it flags."),
    task("Add a machine by hand", "Open Machine.", "Fill in the name and line.", "Save."),
  ], { terms: ["coverage_warning"] }),
  page("/upload", "Upload", "Upload a controller or inventory file.", [
    task("Upload a file", "Choose the file.", "Check the preview.", "Confirm."),
    task("Fix a rejected file", "Read the reason.", "Fix the file or pick another.", "Upload again."),
    task("See what it found", "Open the result.", "Read the devices.", "Open one."),
  ]),
  page("/import", "Import", "Import a list of assets.", [
    task("Import assets", "Choose the file.", "Match the columns.", "Confirm."),
    task("Fix a row", "Open the problem rows.", "Correct them.", "Import again."),
    task("Check the result", "Open the lines.", "Read the machines.", "Fix any missing."),
  ]),
  page("/migrate", "Migrate", "Move your history over from another system.", [
    task("Start a move", "Pick the system you come from.", "Upload its export.", "Check the preview."),
    task("Check it is complete", "Open the move.", "Read the counts.", "Compare with the old system."),
    task("Fix a gap", "Open the gap.", "Add the missing rows.", "Run it again."),
  ]),
  page("/onboard", "Onboard", "Get your first line live.", [
    task("Set up the first line", "Name the line.", "Add its machines.", "Connect its data."),
    task("Invite people", "Open Team.", "Add their emails.", "Pick a role."),
    task("Check it is live", "Open Go live.", "Read the checklist.", "Fix what is open."),
  ]),
  page("/welcome", "Welcome", "Your first 15 minutes: confirm your patch, do one real thing and see your numbers.", [
    task("Confirm your patch", "Pick your line.", "Check the machines.", "Continue."),
    task("Do one real thing", "Pick the suggested job.", "Do it.", "See it count."),
    task("See your numbers", "Open your line.", "Read the first number.", "Click it for the source."),
  ]),
  page("/go-live", "Go live", "From signed up to the first real downtime number in a day.", [
    task("Work the checklist", "Open the first open step.", "Do it.", "Come back for the next."),
    task("Read the proof", "Open Pilot proof.", "Read the baseline and the change.", "Share it."),
    task("Check readiness", "Open Pilot ready.", "Read what is missing.", "Fix it."),
  ], { terms: ["baseline", "pilot_window", "recovered"] }),
  page("/settings/team", "Team", "Who is in the company, their role, and who is invited.", [
    task("Invite someone", "Choose Invite.", "Enter their email and pick a role.", "Send; they get a link."),
    task("Change a role", "Find the person.", "Change their role.", "Save."),
    task("Remove someone", "Find the person.", "Choose Remove.", "Confirm."),
  ]),
  page("/settings/org", "Org", "Departments and reporting lines.", [
    task("Import the org chart", "Choose Import.", "Pick your file.", "Check the preview and confirm."),
    task("Add a department", "Choose Add department.", "Name it and pick its lead.", "Save."),
    task("Change who reports to whom", "Find the person.", "Pick a new manager.", "Save."),
  ]),
  page("/settings/permissions", "Permissions", "Who can do what.", [
    task("See who can open a page", "Pick the page.", "Read each department and level.", "Open and read-only are shown."),
    task("Widen a page", "Open Page access.", "Pick the page.", "Add the department; it is logged."),
    task("Check a change", "Open the audit trail.", "Find the change.", "Read who and when."),
  ]),
  page("/settings/integrations", "Integrations", "MaintainX, Fiix and live data.", [
    task("Connect a system", "Pick the system.", "Enter its address and key.", "Test, then save."),
    task("Add a live connection", "Open Live connections.", "Pick OPC UA, MQTT or a historian.", "Test it; it only reads."),
    task("Check a connection", "Open the connection.", "Read its last data time.", "Fix it if it is old."),
  ]),
  page("/settings/api-keys", "API keys", "Keys for the collector and scripts.", [
    task("Make a key", "Choose New key.", "Name it for what uses it.", "Copy it now; it is not shown again."),
    task("Remove a key", "Find the key.", "Choose Revoke.", "Confirm."),
    task("Check a key is used", "Read its last use.", "Revoke it if unused.", "Make a new one if needed."),
  ]),
  page("/settings/security", "Security", "SSO, export and deletion.", [
    task("Turn on SSO", "Enter your identity provider's details.", "Test sign in.", "Turn it on."),
    task("Export your data", "Choose Export.", "Pick what to include.", "Download."),
    task("Ask for deletion", "Choose Delete.", "Read what goes.", "Confirm."),
  ]),
  page("/settings/kpis", "KPI library", "Formulas and data status.", [
    task("Read a KPI's formula", "Open the KPI.", "Read the formula and source.", "Check the data status."),
    task("Fix missing inputs", "Open the data status.", "Find the missing input.", "Add the data."),
    task("Compare two KPIs", "Open each.", "Read their inputs.", "Check they use the same period."),
  ], { terms: ["oee", "availability", "performance", "quality"] }),
  page("/settings/loss-tree", "Loss tree", "Reasons and fault codes.", [
    task("Add a reason", "Pick the parent.", "Choose Add.", "Name it and save."),
    task("Map a fault code", "Pick the code.", "Choose its reason.", "Save."),
    task("Check unmapped codes", "Open the unmapped list.", "Map the most frequent.", "Check the totals."),
  ]),
  page("/settings/notifications", "Notifications", "Reports and alerts.", [
    task("Choose what you get", "Open the list.", "Switch each on or off.", "Save."),
    task("Schedule a report", "Open Reports, then Schedules.", "Pick report, people and time.", "Save."),
    task("Stop an email", "Use Unsubscribe in the email.", "Confirm.", "It stops at once."),
  ]),
  page("/settings/audit", "Audit trail", "Who did what, when.", [
    task("Find a change", "Filter by person or page.", "Open the entry.", "Read what changed."),
    task("Export the trail", "Choose the period.", "Choose Export.", "Download."),
    task("Check a permission change", "Filter to permissions.", "Open the entry.", "Read who made it."),
  ]),
  page("/settings/guide", "Set up a plant", "The admin guide: set up a plant from zero to reports.", [
    task("Follow the guide", "Start at step one.", "Open the page each step names.", "Tick the step when it is done."),
    task("Jump to a step", "Pick it from the list.", "Read it.", "Open its page."),
    task("Print it", "Choose Print.", "Pick a printer or PDF.", "Keep it by the desk."),
  ]),
  page("/settings", "Settings", "Team, company and connection settings.", [
    task("Open a section", "Pick a section on the left.", "Change the setting.", "Save; it applies to everyone on your team."),
    task("Set a plant up", "Open Set up a plant.", "Follow the steps.", "Tick each as done."),
    task("Find a setting", "Press Ctrl K.", "Type its name.", "Open it."),
  ]),
  page("/admin", "Admin", "Pilot and platform administration.", [
    task("Check health", "Open Health.", "Read what is red.", "Open it for the cause."),
    task("Follow pilots", "Open Pilots.", "Pick a pilot.", "Read its progress."),
    task("See adoption", "Open Adoption funnel.", "Read where people stop.", "Open the step."),
  ]),
  page("/it-review", "IT review", "What IT needs to check before a pilot.", [
    task("Read the pack", "Read each section.", "Note any questions.", "Send them from your own mail."),
    task("Check read-only", "Open the access list.", "Confirm nothing writes to the plant.", "Sign off."),
    task("Share it", "Copy the link.", "Send it to IT.", "It opens without a sign-in."),
  ]),
  page("/before-visit", "Before the visit", "What a shop can tell us days before, without a programmer or an account.", [
    task("Answer the questions", "Read the PLC label.", "Answer the seven questions.", "Show the answer."),
    task("Send the answer", "Copy it as text, or print it.", "Attach the photo of the label.", "Send it to us."),
    task("Open the visit list", "Choose the visit list.", "Print it.", "Take it to the machine."),
  ]),
  page("/before-visit/list", "Visit list", "The one page to take to the machine.", [
    task("Print it", "Choose Print.", "Pick one page.", "Take it with you."),
    task("Run the visit", "Follow the order.", "Read the owner's part aloud.", "Stop if we cannot read it."),
    task("Go back", "Choose Back to the questions.", "Answer them.", "Show the answer."),
  ]),
  page("/use-cases", "Use cases", "Worked examples of what the app does.", [
    task("Find your case", "Read the list.", "Open the closest.", "Read its steps."),
    task("Try it", "Open the case.", "Choose Try.", "Use the sample data."),
    task("Share one", "Open the case.", "Copy the link.", "Send it."),
  ]),
  page("/onboarding", "Onboarding", "A first-time walkthrough.", [
    task("Follow the steps", "Read each step.", "Do it.", "Continue."),
    task("Skip for now", "Choose Skip.", "Find it later in Welcome.", "Continue."),
    task("Get help", "Press ?.", "Read the help.", "Ask from the link."),
  ]),
];
