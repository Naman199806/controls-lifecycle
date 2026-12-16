/** The offline demo's weekly draft: the same fixed template as `draft_update` in rules/project_health.py. No AI. */
import { HEALTH_LABEL } from "@/features/projects/board-logic";
import type { Health } from "./rule";

export function weekStart(today: string): string {
  const d = new Date(`${today}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}

export function draftUpdate(o: { health: Health; week: string; closed: string[]; milestonesDone: string[]; next: { title: string; due_date: string } | null }): string {
  return [
    `Week of ${o.week}: ${o.health.health ? HEALTH_LABEL[o.health.health].toLowerCase() : "not judged"}. ${o.health.reason}`,
    `Closed: ${o.closed.join("; ") || "nothing"}.`,
    ...(o.milestonesDone.length ? [`Milestones reached: ${o.milestonesDone.join("; ")}.`] : []),
    "KPI: no data yet.",
    o.next ? `Next milestone: ${o.next.title}, ${o.next.due_date}.` : "Next milestone: none set.",
  ].join("\n").slice(0, 2000);
}
