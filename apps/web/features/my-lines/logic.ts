/** My lines (brief 233): how a card's numbers read, and where its actions go. No numbers are made up: no data says so. */
import { minutesText } from "../metric-source/format";
import type { LineCardData } from "./types";

const enc = encodeURIComponent;

export const normalText = (normal: number | null | undefined): string =>
  normal == null ? "Normal: not enough history yet" : `Normal ${minutesText(normal)}`;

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
