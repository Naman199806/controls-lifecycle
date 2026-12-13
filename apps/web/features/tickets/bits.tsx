"use client";
/** Small shared pieces: status, priority and kind pills, people avatars, and comment text with @people, #tickets and machines. */
import Link from "next/link";
import type { ReactNode } from "react";
import { Badge, cx } from "@/components/ui/primitives";
import { KIND_LABEL, parseBody, PRIORITY_LABEL, STATUS_LABEL, WAIT_LABEL, type Inline, type TextContext } from "./logic";
import type { OrderStatus, Person, Priority, Ticket, TicketKind } from "./types";

export const STATUS_TONE: Record<OrderStatus, "neutral" | "accent" | "info" | "success"> = {
  new: "neutral", todo: "info", in_progress: "accent", waiting: "neutral", done: "success", verified: "success",
  open: "neutral", assigned: "info", waiting_parts: "neutral",
};
export const PRIORITY_TONE: Record<Priority, "neutral" | "danger" | "accent" | "info"> = { urgent: "danger", high: "accent", normal: "neutral", low: "info" };

export function StatusBadge({ t }: { t: Pick<Ticket, "status" | "wait_reason"> }) {
  return <Badge tone={STATUS_TONE[t.status]}>{STATUS_LABEL[t.status]}{t.status === "waiting" && t.wait_reason ? ` · ${WAIT_LABEL[t.wait_reason]}` : ""}</Badge>;
}
export const PriorityBadge = ({ p }: { p: Priority }) => <Badge tone={PRIORITY_TONE[p]}>{PRIORITY_LABEL[p]}</Badge>;
export const KindBadge = ({ k }: { k: TicketKind }) => <Badge>{KIND_LABEL[k]}</Badge>;

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?";

/** A round badge with initials. The name is always in the label: colour and initials are never the only signal. */
export function Avatar({ person, role }: { person: Person; role?: string }) {
  return (
    <span title={role ? `${role}: ${person.name}` : person.name} aria-label={role ? `${role}: ${person.name}` : person.name}
      className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[10px] font-semibold text-accent-strong ring-1 ring-surface">
      {initials(person.name)}
    </span>
  );
}

/** Owner first, then assignees, as a small stack, for a list row. */
export function PeopleStack({ owner, assignees }: { owner: Person; assignees: Person[] }) {
  return (
    <span className="inline-flex items-center gap-1" data-testid="people">
      <Avatar person={owner} role="Owner" />
      {assignees.length > 0 && <span aria-hidden className="text-ink-faint">→</span>}
      <span className="inline-flex -space-x-1.5">{assignees.slice(0, 3).map((a) => <Avatar key={a.id} person={a} role="Assignee" />)}</span>
      {assignees.length > 3 && <span className="text-xs text-ink-muted">+{assignees.length - 3}</span>}
    </span>
  );
}

function InlineView({ i, numberToId }: { i: Inline; numberToId: (n: string) => string | null }): ReactNode {
  switch (i.t) {
    case "text": return i.text;
    case "bold": return <strong>{i.text}</strong>;
    case "mention": return <span className="rounded bg-accent-soft px-1 font-medium text-accent-strong">{i.text}</span>;
    case "machine": return <Link className="text-accent-strong hover:underline" href={`/machines/${encodeURIComponent(i.id)}`}>{i.text}</Link>;
    case "ticket": {
      const id = numberToId(i.number);
      return id ? <Link className="font-medium text-accent-strong hover:underline" href={`/tickets/${encodeURIComponent(id)}`}>{i.text}</Link> : <span>{i.text}</span>;
    }
  }
}

/** Plain text with simple formatting. Text only: nothing in it is ever treated as markup. */
export function RichText({ text, ctx, numberToId, className }: { text: string; ctx: TextContext; numberToId: (n: string) => string | null; className?: string }) {
  const blocks = parseBody(text, ctx);
  return (
    <div className={cx("space-y-2 text-sm text-ink [overflow-wrap:anywhere]", className)}>
      {blocks.map((b, bi) => b.t === "p"
        ? <p key={bi} className="whitespace-pre-wrap">{b.inline.map((i, k) => <span key={k}>{InlineView({ i, numberToId })}</span>)}</p>
        : <ul key={bi} className="list-disc space-y-0.5 pl-5">{b.items.map((it, ii) => <li key={ii}>{it.map((i, k) => <span key={k}>{InlineView({ i, numberToId })}</span>)}</li>)}</ul>)}
    </div>
  );
}
