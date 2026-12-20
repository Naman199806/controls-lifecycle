/** Brief 239: the next step an empty page offers, and who to ask when the viewer may not take it. */
import type { AccessView } from "../access/logic";

export const STEPS = {
  connectLine: { label: "Connect your first line", href: "/plants", page: "lines", doIt: "add your first plant and line" },
  importOrg: { label: "Import your org", href: "/settings/org", page: "org", doIt: "import the org chart" },
  tagStops: { label: "Tag yesterday's stops", href: "/floor/stops", page: "floor", doIt: "tag yesterday's stops" },
  setGoal: { label: "Set a goal", href: "/goals", page: "goals", doIt: "set a goal" },
  startTemplate: { label: "Start from a template", href: "/projects", page: "projects", doIt: "start a project from a template" },
} as const;

export type StepKey = keyof typeof STEPS;

/** Brief 288: the help section each empty state links to (a page's help entry and one of its task ids). */
export const STEP_HELP: Record<StepKey, { route: string; task: string }> = {
  connectLine: { route: "/add-data", task: "add-a-file" },
  importOrg: { route: "/settings/org", task: "import-the-org-chart" },
  tagStops: { route: "/floor", task: "tag-a-stop" },
  setGoal: { route: "/goals", task: "set-a-goal" },
  startTemplate: { route: "/projects", task: "start-a-project" },
};

/** `allowed`: the page's own answer (the server's `can_edit`), when it has one. Read-only counts as not allowed. */
export function nextStep(key: StepKey, view: AccessView | null, allowed?: boolean): { can: boolean; ask: string } {
  const can = allowed ?? (!view || view.admin || view.pages[STEPS[key].page] === "open");
  return { can, ask: `Ask ${view?.adminName ?? "your admin"} to ${STEPS[key].doIt}.` };
}
