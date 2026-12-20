/** Brief 288: help for plant, department, goal and report pages. */
import { page, task, type HelpPage } from "../types";

export const LEADERSHIP_PAGES: HelpPage[] = [
  page("/plant", "Plant", "One plant from the top down: lines, departments, goals and people.", [
    task("Read the plant", "Read the top losses.", "Open the line with the most.", "Come back for the next."),
    task("Check a department", "Open Departments.", "Pick one.", "Read its goals and open work."),
    task("Review the week", "Open the review.", "Read what changed.", "Assign what needs an owner."),
  ], { terms: ["oee", "availability"] }),
  page("/plants", "Plants", "One plant and its lines side by side.", [
    task("Compare lines", "Open the plant overview.", "Read the lines side by side.", "Open the one furthest behind."),
    task("Share with another plant", "Open Sharing.", "Choose what to share.", "Save."),
    task("See the roadmap", "Open Roadmap.", "Read what is planned.", "Open an item for its owner."),
  ], { terms: ["oee"] }),
  page("/company", "Company", "All plants side by side, with totals and where to help.", [
    task("Compare plants", "Read the plants side by side.", "Find the one furthest behind.", "Open it."),
    task("Read the totals", "Read the totals at the top.", "Click a number for where it comes from.", "Copy it as text."),
    task("Find where to help", "Open the weakest plant.", "Read its biggest loss.", "Assign help."),
  ], { terms: ["oee", "recovered"] }),
  page("/departments", "Departments", "Each department's goals, KPIs and work.", [
    task("Open your department", "Pick it from the list.", "Read its goals and KPIs.", "Open the work list."),
    task("Find overdue work", "Open the department's work.", "Sort by age.", "Open the oldest."),
    task("Add an idea", "Open the department's work.", "Choose Add idea.", "Describe it and save."),
  ]),
  page("/team", "Team", "Your people's goals, KPIs, projects and 1:1 prep.", [
    task("Prepare a 1:1", "Pick the person.", "Read their goals and what changed.", "Open anything overdue."),
    task("See a person's page", "Pick the person.", "Open their one-pager.", "Print it for the review."),
    task("See team projects", "Open Projects.", "Read by owner.", "Open one that is late."),
  ]),
  page("/people", "People", "What one person contributed, from facts with sources.", [
    task("Read a contribution", "Open the person.", "Read each item and its source.", "Open the source."),
    task("Print the one-pager", "Open the one-pager.", "Choose the period.", "Print it."),
    task("Check a fact", "Click the fact.", "Read where it came from.", "Tell the owner if it is wrong."),
  ]),
  page("/goals", "Goals", "Company goals split down to plants, departments, teams and people.", [
    task("Set a goal", "Choose New goal.", "Pick the measure and the target.", "Assign the owner and save."),
    task("Split a goal down", "Open the goal.", "Add a goal under it for a plant or department.", "Check the totals still add up."),
    task("Check progress", "Open the goal.", "Read what moved it.", "Open the work that is behind."),
  ]),
  page("/projects", "Projects", "Plan work as boards, tables and timelines.", [
    task("Start a project", "Choose New.", "Start from a template or blank.", "Name it and add the first tasks."),
    task("Move work along", "Open the board.", "Drag a task to the next column.", "Check who has it."),
    task("See the timeline", "Switch to Timeline.", "Find the late bar.", "Open it."),
  ]),
  page("/reports", "Reports", "Numbers and the story behind them, ready to share.", [
    task("Make a report", "Choose the period and the line.", "Check the numbers and any coverage warning.", "Share or print the report."),
    task("Schedule it", "Open Schedules.", "Pick the report, who gets it and when.", "Save."),
    task("Check a number", "Click the number.", "Read the formula and inputs.", "Fix missing data if it shows."),
  ], { terms: ["oee", "baseline", "recovered", "coverage_warning"], departments: {
    plant_leadership: { purpose: "The plant's numbers and story for the week or month, ready to share.", tasks: [
      task("Send the weekly report", "Choose the plant and the week.", "Read the coverage warning first.", "Share it."),
      task("Compare with the baseline", "Pick the baseline period.", "Read the change.", "Open the biggest mover."),
      task("Schedule it", "Open Schedules.", "Pick who gets it.", "Save."),
    ] },
  } }),
  page("/roi", "ROI", "A simple estimate of what fewer stops are worth.", [
    task("Estimate the value", "Enter stops per month and cost per minute.", "Read the estimate.", "Change an input to see the effect."),
    task("Use your own numbers", "Replace the sample numbers.", "Read the new estimate.", "Share it."),
    task("See how it is worked out", "Open the formula.", "Read each input.", "Check the source."),
  ], { terms: ["recovered"] }),
];
