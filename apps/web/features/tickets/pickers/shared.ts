import type { Change } from "../logic";
import type { Ticket } from "../types";

/** Every field gets the ticket, the plant's other tickets, how to change this one, and whether it may. */
export interface PickerProps { t: Ticket; all: Ticket[]; run: (c: Change) => void; canEdit: boolean }

export const whenShort = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const REMOVE = "min-h-11 min-w-11 text-ink-muted hover:text-ink md:min-h-6 md:min-w-6";
