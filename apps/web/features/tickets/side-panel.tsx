"use client";
/** The ticket's side panel: owner, assignees, team, kind, priority, due, place, labels, links, parts, project, following. */
import { useState, type ReactNode } from "react";
import { Button, Card, Input, Select } from "@/components/ui/primitives";
import { Avatar } from "./bits";
import { KIND_LABEL, PRIORITY_LABEL, type Change } from "./logic";
import { LabelsPicker } from "./pickers/labels";
import { LinksPicker } from "./pickers/links";
import { PartsPicker } from "./pickers/parts";
import { PlacePicker } from "./pickers/place";
import { ProjectPicker } from "./pickers/project";
import { AssigneePicker, TeamPicker } from "./pickers/team";
import { ME, usePeople } from "./store";
import { PRIORITIES, TICKET_KINDS, type Ticket } from "./types";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="space-y-1 px-4 py-3"><h3 className="text-xs font-medium text-ink-muted">{label}</h3>{children}</div>;
}

export function SidePanel({ t, all, apply, canEdit }: {
  t: Ticket; all: Ticket[]; apply: (c: Change) => string | null; canEdit: boolean;
}) {
  const people = usePeople();
  const [error, setError] = useState("");
  const run = (c: Change) => setError(apply(c) ?? "");
  const f = { t, all, run, canEdit };
  const following = t.followers.some((x) => x.id === ME.id);
  return (
    <aside aria-label="Ticket details" className="space-y-4">
      <Card className="divide-y divide-line">
        <Row label="Owner (accountable)">
          {canEdit ? (
            <Select aria-label="Owner" value={t.owner.id} onChange={(e) => { const p = people.find((x) => x.id === e.target.value); if (p) run({ kind: "owner", to: p }); }}>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          ) : <p className="flex items-center gap-2 text-sm"><Avatar person={t.owner} />{t.owner.name}</p>}
        </Row>
        <Row label="Assignees (doing the work)">
          <AssigneePicker {...f} />
        </Row>
        <Row label="Team">
          <TeamPicker {...f} />
        </Row>
        <Row label="Kind and priority">
          <div className="grid grid-cols-2 gap-2">
            <Select aria-label="Kind" value={t.kind} disabled={!canEdit} onChange={(e) => run({ kind: "ticket_kind", to: e.target.value as Ticket["kind"] })}>
              {TICKET_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select>
            <Select aria-label="Priority" value={t.priority} disabled={!canEdit} onChange={(e) => run({ kind: "priority", to: e.target.value as Ticket["priority"] })}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
            </Select>
          </div>
        </Row>
        <Row label="Due">
          <Input type="date" aria-label="Due date" value={t.due_on ?? ""} disabled={!canEdit} onChange={(e) => run({ kind: "due", to: e.target.value || null })} />
        </Row>
        <Row label="Line and machine">
          <PlacePicker {...f} />
        </Row>
        <Row label="Labels">
          <LabelsPicker {...f} />
        </Row>
        <Row label="Linked">
          <LinksPicker {...f} />
        </Row>
        <Row label="Parts">
          <PartsPicker {...f} />
        </Row>
        <Row label="Project">
          <ProjectPicker {...f} />
        </Row>
        <Row label="Visibility">
          <label className="flex min-h-9 items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 h-5 w-5" checked={t.restricted} disabled={!canEdit} onChange={(e) => run({ kind: "restricted", to: e.target.checked })} />
            <span>Restricted<span className="block text-xs text-ink-muted">Only the owner, assignees and admins can open it. Use for HR or a safety incident. Everyone in the plant sees tickets otherwise.</span></span>
          </label>
        </Row>
        <Row label="Following">
          <Button aria-pressed={following} onClick={() => run({ kind: "follow", on: !following })}>{following ? "Following · stop" : "Follow"}</Button>
          <p className="text-xs text-ink-muted">{t.followers.length} following: the owner, assignees, commenters and anyone @mentioned follow on their own.</p>
        </Row>
      </Card>
      {error && <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}
    </aside>
  );
}
