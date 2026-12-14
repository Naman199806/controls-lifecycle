"use client";
/** Step 4: people (brief 196): line owner and maintenance lead; everyone else comes in through the invite flow. */
import { useState } from "react";
import Link from "next/link";
import { Field, Input } from "@/components/ui/primitives";
import { savePeople } from "./api";
import type { People, Setup } from "./types";
import { SaveState, StepFooter, useSaver } from "./wizard-bits";

export function PeopleStep({ setup, onSaved, goto }: { setup: Setup; onSaved: (s: Setup) => void; goto: (n: number) => void }) {
  const [owner, setOwner] = useState(setup.people.owner?.name ?? "");
  const [lead, setLead] = useState(setup.people.maintenance_lead?.name ?? "");
  const { save, busy, error, savedAt } = useSaver(onSaved);
  const body = (): People => ({
    owner: owner.trim() ? { name: owner.trim(), user_id: setup.people.owner?.name === owner.trim() ? setup.people.owner.user_id : null } : null,
    maintenance_lead: lead.trim() ? { name: lead.trim(), user_id: setup.people.maintenance_lead?.name === lead.trim() ? setup.people.maintenance_lead.user_id : null } : null,
  });
  return (
    <div className="space-y-5">
      <p className="text-sm text-ink-muted">Who answers for this line? You can leave both empty now and fill them in before you finish.</p>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Line owner" hint="Decides what gets fixed first"><Input className="h-10" value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Olga Owner" /></Field>
        <Field label="Maintenance lead" hint="Leads the technicians on this line"><Input className="h-10" value={lead} onChange={(e) => setLead(e.target.value)} placeholder="Tom Tech" /></Field>
      </div>
      <div className="rounded-md border border-line bg-surface-sunken px-3 py-3 text-sm text-ink">
        <p className="font-medium">Members</p>
        <p className="mt-1 text-ink-muted">Invite the rest of the team with their role and this line preset. Invites are links you send yourself.</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <Link className="inline-flex min-h-11 items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-sunken md:min-h-0" href="/settings/team">Invite people</Link>
          <Link className="inline-flex min-h-11 items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-sunken md:min-h-0" href={`/lines/${encodeURIComponent(setup.line_id)}/members`}>Line members</Link>
        </div>
      </div>
      <SaveState busy={busy} error={error} savedAt={savedAt} />
      <StepFooter back onBack={() => goto(3)} next busy={busy} onNext={async () => { if (await save(() => savePeople(setup.line_id, body(), 4))) goto(5); }} />
    </div>
  );
}
