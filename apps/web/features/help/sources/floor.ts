/** Brief 288: help for the pages people use on the floor and on a line. Plain words; steps name what is on screen. */
import { num, page, task, type HelpPage } from "../types";

export const FLOOR_PAGES: HelpPage[] = [
  page("/", "Home", "Today's answer for your role: what needs you now and how the line is doing.", [
    task("Find what needs you first", "Read the top card: it names the one thing to do first.", "Open the item it points to.", "Come back here to see what changed."),
    task("Check how your line is doing", "Look at the status of your lines under the top card.", "Open a line to see its losses.", "Use the ? on that page if a word is new."),
    task("Jump to anything", "Press Ctrl K (Cmd K on a Mac).", "Type a machine, part, fault code or page name.", "Pick a result with Enter."),
  ], { terms: ["oee", "availability"], departments: {
    maintenance: { purpose: "Your jobs and the machines that need you now.", tasks: [
      task("Start your shift", "Open My work from the top card.", "Take the first job on the list.", "Mark it done when finished."),
      task("See what is down", "Look at the stopped machines under the top card.", "Open one for its fault and history.", "Use Troubleshoot when a fault code shows."),
      task("Find a manual or part", "Press Ctrl K.", "Type the machine or catalog number.", "Open the result."),
    ] },
    plant_leadership: { purpose: "Where the plant stands today and what needs a decision.", tasks: [
      task("Read the plant in a minute", "Read the top card for the biggest loss.", "Open the plant for lines and departments.", "Come back tomorrow to see what changed."),
      task("Check a goal", "Open Goals from the menu.", "Pick the goal that matters this quarter.", "Read what moved it and who owns it."),
      task("Share the week", "Open Reports.", "Choose the period.", "Share or print the report."),
    ] },
  } }),
  page("/my-lines", "My lines", "The lines you own, with what needs you first.", [
    task("See which line needs you", "Read the cards from the top: the first needs you most.", "Check the status and the biggest loss on the card.", "Open the card for the line."),
    task("Understand a number on a card", "Click the number with a dotted underline.", "Read the formula and the data behind it.", "Copy it as text to share."),
    task("Add a line you own", "Open Settings, then My lines.", "Pick the line from the list.", "Come back here to see it."),
  ], { terms: ["oee", "availability", "mttr"], numbers: [num("Downtime minutes", "Minutes the line was stopped in the period shown.")] }),
  page("/lines", "Plants and lines", "Pick your plant or line to see its status, work and losses.", [
    task("Open a line", "Choose your plant, then your line.", "Read the status and the biggest loss at the top.", "Open a tab for work, stops or the setup."),
    task("Find why a line lost time", "Open the line.", "Open its stops or downtime tab.", "Open the biggest stop to see its fault and fix."),
    task("Add or change who is on a line", "Open the line, then Members.", "Add a person or change their role.", "Save; it applies right away."),
  ], { terms: ["oee", "mttr", "repeat_stop"], numbers: [num("Open work", "Work orders and tickets on this line not yet closed.")] }),
  page("/lines/*/pm", "Preventive maintenance", "The planned checks for this line, when each is due and who has it.", [
    task("See what is due", "Sort by due date.", "Open the first check.", "Do it and mark it done."),
    task("Add a check", "Choose Add check.", "Pick the machine, the task and how often.", "Save; it appears on the due list."),
    task("Find a missed check", "Filter by overdue.", "Open the oldest.", "Reschedule it or do it now."),
  ], { terms: ["planned_stop"] }),
  page("/lines/*/data", "Line data", "What data this line has, where it comes from and how fresh it is.", [
    task("Check the data is fresh", "Read the status on each source.", "Open one that shows old data.", "Follow the fix it suggests."),
    task("Add a source", "Choose Add data.", "Pick the file or connection type.", "Check the preview, then confirm."),
    task("Read a coverage warning", "Open the warning.", "See which hours or machines are missing.", "Add the missing data, or accept the gap."),
  ], { terms: ["coverage_warning"] }),
  page("/lines/*/kpis", "Line KPIs", "The numbers for this line, each with its formula and data status.", [
    task("Read a KPI", "Find it in the list.", "Click the number to see its formula and inputs.", "Check the data status beside it."),
    task("Compare with before", "Pick the baseline period.", "Read the change next to each KPI.", "Open one that moved the most."),
    task("Fix a wrong number", "Open the KPI's data status.", "Find the input that is missing or old.", "Add the data, then check it again."),
  ], { terms: ["oee", "availability", "performance", "quality", "baseline"] }),
  page("/lines/*", "Line", "One line: its status, work, stops, people and setup.", [
    task("Read the line's status", "Read the status and the biggest loss at the top.", "Open the tab for what you need: work, stops or setup.", "Use Back to return to your lines."),
    task("Open a machine on the line", "Open the machines tab.", "Pick the machine.", "Read its history, parts and faults."),
    task("Change who is on the line", "Open Members.", "Add a person or change a role.", "Save."),
  ], { terms: ["oee", "mttr"] }),
  page("/machines", "Machines", "Every machine with its history, parts, faults and manuals.", [
    task("Find a machine", "Search or pick from the list.", "Open it.", "Check its status at the top."),
    task("See what happened before", "Open the machine's history.", "Read past stops and fixes, newest first.", "Open one to see what was done."),
    task("Work out a fault", "Open Troubleshoot on the machine.", "Enter the fault code.", "Read the likely causes and what fixed it before."),
  ], { terms: ["mtbf", "mttr"], departments: {
    controls: { purpose: "Every machine with its devices, logic and fault history.", tasks: [
      task("Find a machine's devices", "Open the machine.", "Open its devices.", "Check the lifecycle status of each."),
      task("Trace a fault", "Open Fault trace on the machine.", "Pick the fault.", "Follow the logic that raised it."),
      task("Record what you changed", "Open the machine's changes.", "Add what you changed and why.", "Save it for review."),
    ] },
  } }),
  page("/floor", "Floor view", "Your machines on the floor, with the status of each, and the phone tools for the shift.", [
    task("See the floor", "Find the machine on the layout.", "Tap it to see what it is doing now.", "Open it for history and open work."),
    task("Tag a stop", "Open Stops.", "Pick the stop and choose its reason.", "Save; the next person sees it."),
    task("Scan a machine", "Open the scan tool.", "Point it at the machine's tag.", "Read its page or raise a ticket."),
  ], { terms: ["availability"], numbers: [num("Running, stopped, idle", "What the machine is doing right now, from its latest signal.")] }),
  page("/walkdown", "Walkdown", "Record what you see on the floor, machine by machine.", [
    task("Start a walkdown", "Pick your line.", "Choose Start.", "Go machine by machine."),
    task("Record a machine", "Mark it fine, or add a note.", "Add a photo if it helps.", "Go to the next machine."),
    task("Finish and send", "Check the list of notes.", "Choose Finish.", "The notes go for review."),
  ], { terms: ["near_miss"] }),
  page("/work-orders", "Work orders", "Planned and open maintenance work in one list.", [
    task("Find a work order", "Filter by line, status or who it is for.", "Open one to see the machine and history.", "Check what was done last time."),
    task("Close a work order", "Open it.", "Add what was done and the parts used.", "Choose Close."),
    task("Raise a work order", "Choose New.", "Pick the machine and describe the job.", "Save; it goes on the list."),
  ], { terms: ["planned_stop"], departments: {
    maintenance: { purpose: "Your open jobs and the history of each machine.", tasks: [
      task("Take the next job", "Filter to your own.", "Open the first.", "Read the machine's last fix before you start."),
      task("Close it properly", "Add what you did and the parts used.", "Say what fixed it in your own words.", "Choose Close."),
      task("Report a repeat", "Open the machine's history.", "Check for the same fault in 14 days.", "Raise a ticket if it keeps coming back."),
    ] },
  } }),
  page("/incidents", "Incidents", "Every stop and what was done about it.", [
    task("Scan the stops", "Read the list, newest first.", "Filter by line or machine.", "Open the biggest."),
    task("Add the fix", "Open the stop.", "Add what was done.", "Save so the next person finds it."),
    task("Write up a stop", "Open the stop.", "Choose Report.", "Share or print it."),
  ], { terms: ["mttr", "repeat_stop"] }),
  page("/my-work", "My work", "Your own jobs for this shift, in the order to do them.", [
    task("Start your jobs", "Start with the first job on the list.", "Open it for the machine, parts and last fix.", "Mark it done when finished."),
    task("Hand a job on", "Open the job.", "Choose a new owner.", "Add a note for them."),
    task("Add something you found", "Choose New.", "Pick the machine.", "Describe it; it goes on the list."),
  ], { terms: ["planned_stop"] }),
  page("/capture", "Capture a fix", "Write the fix down while it is fresh so the next person finds it.", [
    task("Capture a fix", "Pick the machine and the fault.", "Say or type what you did, in your own words.", "Save: it is reviewed before others see it."),
    task("Add a photo", "Choose Add photo.", "Take or pick one.", "It saves with the fix."),
    task("Fix a mistake", "Open the fix from the machine's history.", "Edit the words.", "Save; it is reviewed again."),
  ], { terms: ["mttr"] }),
  page("/review", "Review", "Suggestions waiting for a person to approve or send back.", [
    task("Review one", "Open the oldest suggestion.", "Check it against what you know.", "Approve it or send it back with a reason."),
    task("See what you sent back", "Filter by sent back.", "Open one.", "Read the reason you gave."),
    task("Clear the queue", "Work from the oldest.", "Approve the sure ones.", "Ask the author about the rest."),
  ]),
  page("/alerts", "Alerts", "What needs someone now, newest first.", [
    task("Handle an alert", "Read the top alert.", "Open it to see the machine and cause.", "Acknowledge it or hand it to someone."),
    task("Quiet a noisy alert", "Open Alert settings.", "Pick the alert.", "Change who gets it or when."),
    task("Check alerts are healthy", "Open Health.", "Read which alerts fire most.", "Fix the ones nobody acts on."),
  ], { terms: ["repeat_stop"] }),
  page("/me", "Me", "Your alerts, scorecard and settings, in one place.", [
    task("Set your quiet hours", "Open Alerts.", "Choose your quiet hours and limits.", "Save."),
    task("Read your scorecard", "Open Scorecard.", "Read your goals and what changed.", "Open anything overdue."),
    task("See wins and papercuts", "Open Wins or Papercuts.", "Read what you reported.", "Add one."),
  ]),
  page("/hmi", "HMI", "Lineside screens for operators and technicians.", [
    task("Open a machine's screen", "Pick the machine.", "Open its screen.", "Read the status."),
    task("Understand an alarm", "Tap the alarm.", "Read what it means.", "Follow what to do."),
    task("Set up a screen", "Open the machine's setup.", "Choose what to show.", "Save."),
  ]),
  page("/voice", "Voice notes", "Spoken notes from the floor, turned into text to review.", [
    task("Record a note", "Press record and speak.", "Read the text it made and fix any word.", "Save it to the machine or the shift."),
    task("Find a note", "Pick the line.", "Open the list.", "Play it or read it."),
    task("Fix the text", "Open the note.", "Edit the words.", "Save."),
  ]),
  page("/workspace", "Workspace", "Handover and review items in one place.", [
    task("Hand over a shift", "Open Handover.", "Add what the next shift must know.", "Save."),
    task("Read a handover", "Open Handover.", "Read the newest first.", "Open any item it names."),
    task("Clear your items", "Open an item.", "Do or hand it on.", "Mark it done."),
  ]),
  page("/screen", "Line screen", "A wall display for one line: status, losses and what is next.", [
    task("Put it on a screen", "Open the address on the display.", "Make it full screen.", "Leave it; it refreshes itself."),
    task("Read the status", "Look at the big status.", "Read the top loss.", "Walk to the machine it names."),
    task("Change the line", "Change the line name in the address.", "Reload.", "Check the title."),
  ]),
  page("/book", "Line book", "Contacts, settings, recipes and safety rules per line and machine.", [
    task("Find a setting or contact", "Pick the line or machine.", "Open its page.", "Read the entry."),
    task("Propose a change", "Open the entry.", "Choose Propose a change.", "Add the reason; it goes for approval."),
    task("Approve a change", "Open the change.", "Check what is different.", "Approve it or send it back."),
  ]),
  page("/tickets", "Tickets", "Every problem as one ticket with owner, assignee, comments and files.", [
    task("Raise a ticket", "Choose New.", "Pick the machine and describe the problem.", "Save; the owner is told."),
    task("Work your tickets", "Open Mine.", "Open the first.", "Comment, attach files or close it."),
    task("See a team's load", "Open Teams.", "Open Workload.", "Move tickets to whoever has room."),
  ]),
];
