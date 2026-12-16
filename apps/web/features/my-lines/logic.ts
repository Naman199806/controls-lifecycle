/** My lines (brief 233): how a card's numbers read, and where its actions go. No numbers are made up: no data says so. */
import type { LineCardData } from "./types";

export const NO_DATA = "No data yet";
const enc = encodeURIComponent;

export const minutes = (v: number | null | undefined): string => (v == null ? NO_DATA : `${Math.round(v)} min`);
export const percent = (v: number | null | undefined): string => (v == null ? NO_DATA : `${Math.round(v * 10) / 10}%`);

export const normalText = (normal: number | null | undefined): string =>
  normal == null ? "Normal: not enough history yet" : `Normal ${Math.round(normal)} min`;

export const goalText = (goal: number | null | undefined): string => (goal == null ? "No goal set" : `Goal ${percent(goal)}`);

export interface Action { label: string; href: string }

/** The one-click actions of a card: each opens the existing flow. */
export function actions(card: LineCardData): Action[] {
  const id = enc(card.line_id);
  const out: Action[] = [
    { label: "Tag stops", href: `/floor/stops?l=${id}` },
    { label: "Weekly review", href: `/lines/${id}/review` },
  ];
  const change = card.changes_waiting.items[0];
  if (change) out.push({ label: "Approve change", href: change.href });
  out.push({ label: "Start a ticket", href: card.machine_id ? `/tickets/new?machine=${enc(card.machine_id)}` : "/tickets/new" });
  return out;
}

export const ownerText = (card: LineCardData): string =>
  card.owner ? [card.owner.name, card.owner.department].filter(Boolean).join(", ") : "No owner";

export const TIE_LABEL = { owner: "Owner", solid: "Reports to owner", dotted: "Dotted line" } as const;
