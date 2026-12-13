"use client";
/** Admin › First-week nudges (brief 193): the messages a new user would get on day 1, 3 and 7, computed from their data.
 *  Preview only. Nothing is sent from this page. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Card, CardHeader, Field, PageHeader, Select } from "@/components/ui/primitives";
import { nudgesFor } from "./logic";
import { SAMPLE_USERS } from "./sample";

export function NudgesPanel() {
  const [id, setId] = useState(SAMPLE_USERS[0].id);
  const user = SAMPLE_USERS.find((u) => u.id === id)!;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="First-week nudges" description="The messages a new person gets on day 1, day 3 and day 7. This is a preview. Nothing is sent." />
      <Field label="Preview for" hint="Sample people. Each message is worked out from their stop log and fixes.">
        <Select value={id} onChange={(e) => setId(e.target.value)}>
          {SAMPLE_USERS.map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
        </Select>
      </Field>
      <ol className="space-y-3">
        {nudgesFor(user).map((n) => (
          <li key={n.day}>
            <Card data-testid="nudge" data-day={n.day} aria-label={`Day ${n.day}`}>
              <CardHeader title={n.title} subtitle={<Badge>Day {n.day}</Badge>} />
              <div className="space-y-3 px-4 pb-4">
                <p className="text-sm text-ink-muted">{n.body}</p>
                <Link href={n.href} className="text-sm font-medium text-accent hover:underline">{n.cta}</Link>
              </div>
            </Card>
          </li>
        ))}
      </ol>
    </div>
  );
}
