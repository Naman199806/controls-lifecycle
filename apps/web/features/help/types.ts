/**
 * Brief 288: the shape of one page's help. Every page's help is written once, as data under `sources/`, and the panel,
 * the search index, the admin guide and the empty-state links are all built from it, so they cannot drift apart.
 */
import type { GlossaryKey } from "../../lib/glossary";

export type Department = "plant_leadership" | "production" | "maintenance" | "quality" | "controls" | "process_engineering" | "continuous_improvement" | "npi";

/** One of the three most common jobs on a page, with the moves to do it. `id` is the anchor an empty state links to. */
export interface HelpTask { id: string; title: string; steps: string[] }

/** A number on the page. With `term` it is explained from the glossary; without, `means` says it in one line. */
export interface HelpNumber { name: string; means?: string; term?: GlossaryKey }

/** Where a department reads the page differently: its own purpose line and/or its own three tasks. */
export interface HelpVariant { purpose?: string; tasks?: HelpTask[] }

export interface HelpPage {
  /** A path prefix; `*` stands for one dynamic segment ("/lines/*\/pm"). The longest match wins. */
  route: string;
  title: string;
  purpose: string;
  /** Exactly three. */
  tasks: HelpTask[];
  numbers?: HelpNumber[];
  /** Glossary terms shown as "Words used here". */
  terms?: GlossaryKey[];
  departments?: Partial<Record<Department, HelpVariant>>;
}

/** Short builders so the source files stay readable. */
export const task = (title: string, ...steps: string[]): HelpTask => ({
  id: title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""), title, steps,
});

export const num = (name: string, means: string): HelpNumber => ({ name, means });
export const term = (t: GlossaryKey): HelpNumber => ({ name: t, term: t });

export function page(route: string, title: string, purpose: string, tasks: [HelpTask, HelpTask, HelpTask],
  extra: Partial<Pick<HelpPage, "numbers" | "terms" | "departments">> = {}): HelpPage {
  return { route, title, purpose, tasks, ...extra };
}
