"use client";
/** Small shared pieces of the line book screens (brief 202). */
import { useSyncExternalStore } from "react";
import { Badge, Select } from "@/components/ui/primitives";
import { describeError } from "@/components/ui/error-notice";
import { BOOK_USE_API, myName, setMyName } from "./api";
import { DEMO_PEOPLE, getActor, setActor, subscribe } from "./mock";
import { STATUS_LABEL, TEAM_STATE_LABEL } from "./logic";
import type { ChangeStatus, TeamDecision } from "./types";

export const enc = encodeURIComponent;

const STATUS_TONE: Record<ChangeStatus, "neutral" | "accent" | "info" | "success" | "danger"> = {
  draft: "neutral", in_review: "info", approved: "accent", published: "success", rejected: "danger", changes_requested: "accent", withdrawn: "neutral",
};
export const StatusBadge = ({ status }: { status: ChangeStatus }) => <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>;

const TEAM_TONE: Record<TeamDecision, "neutral" | "accent" | "success" | "danger"> = { pending: "neutral", approved: "success", rejected: "danger", changes: "accent" };
export const TeamBadge = ({ state }: { state: TeamDecision }) => <Badge tone={TEAM_TONE[state]}>{TEAM_STATE_LABEL[state]}</Badge>;

/** The error text a person should read (never a code or a stack). */
export const errText = (e: unknown): string => describeError(e).message;

/** Who is acting. The demo lets one person walk through every team's part; the real app signs you in, so only a name is asked once. */
export function useActor(): { id: string; name: string } {
  const id = useSyncExternalStore(subscribe, () => getActor().id, () => "me");
  return { id, name: getActor().name };
}

export function ActorBar() {
  const actor = useActor();
  if (BOOK_USE_API) {
    return (
      <label className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
        <span>Posting as</span>
        <input aria-label="Your name" defaultValue={myName()} placeholder="Your name" maxLength={120}
          onBlur={(e) => setMyName(e.target.value)} className="h-8 w-44 rounded-md border border-line-strong bg-surface px-2 text-sm text-ink" />
      </label>
    );
  }
  return (
    <label className="flex flex-wrap items-center gap-2 text-xs text-ink-muted" data-testid="actor-bar">
      <span>Demo: act as</span>
      <Select aria-label="Act as" value={actor.id} onChange={(e) => setActor(e.target.value)} className="h-8 w-48">
        {DEMO_PEOPLE.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </Select>
      <span className="max-w-xs">The demo has no sign-in: pick a person to approve for their team.</span>
    </label>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return <p role="status" className="px-1 py-6 text-sm text-ink-muted">{label}…</p>;
}
