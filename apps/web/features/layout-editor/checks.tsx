"use client";
/** The checks, shown while drawing: what stops publishing first, then advice. Pressing one picks what it is about. Above
 *  them, what is offered about belts (brief 351): nothing is changed until a person takes it. */
import { useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import type { Join, Offer } from "./belts";
import type { Check } from "./logic";
import type { Drawing } from "./types";

const SHORT = 4;

function Group({ title, checks, onPick, tone }: { title: string; checks: Check[]; onPick: (c: Check) => void; tone: string }) {
  const [all, setAll] = useState(false);
  if (!checks.length) return null;
  return (
    <Card aria-label={title} className={`p-2 ${tone}`}>
      <h2 className="px-1 text-sm font-semibold text-ink">{title}</h2>
      <ul className="max-h-64 overflow-y-auto">
        {(all ? checks : checks.slice(0, SHORT)).map((c, n) => (
          <li key={`${c.code}-${c.item_ids.join()}-${c.machine_id ?? ""}-${n}`}>
            <button type="button" className="min-h-11 w-full rounded-md px-1 text-left text-sm text-ink underline hover:bg-surface-sunken" onClick={() => onPick(c)}>{c.message}</button>
          </li>
        ))}
      </ul>
      {checks.length > SHORT && <Button variant="ghost" className="min-h-11" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${checks.length}`}</Button>}
    </Card>
  );
}

export function Checks({ checks, ready, onPick }: { checks: Check[]; ready: boolean; onPick: (c: Check) => void }) {
  return (
    <div className="space-y-2" aria-live="polite">
      <Group title="Fix before publishing" tone="border-danger" checks={checks.filter((c) => c.blocks)} onPick={onPick} />
      <Group title="Worth a look" tone="" checks={checks.filter((c) => !c.blocks)} onPick={onPick} />
      {ready && !checks.length && <p className="text-sm text-success">Nothing overlaps and the line is connected.</p>}
    </div>
  );
}

export function Offers({ drawing, offers, joins, onAttach, onJoin }: {
  drawing: Drawing; offers: Offer[]; joins: Join[]; onAttach: (some: Offer[]) => void; onJoin: (j: Join) => void;
}) {
  if (!offers.length && !joins.length) return null;
  const name = (id: string) => drawing.items.find((i) => i.id === id)?.label || "a machine";
  const [first] = offers;
  return (
    <Card aria-label="Belts" className="space-y-1 px-2 py-1">
      {joins.map((j) => (
        <Button key={`${j.from} ${j.to}`} className="mr-2 min-h-11" onClick={() => onJoin(j)}>Join {name(j.from)} to {name(j.to)}</Button>
      ))}
      {first && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
          <p className="px-1">{name(first.item)} touches {name(first.from)} and {name(first.to)}{offers.length > 1 ? `, and ${offers.length - 1} more` : ""}.</p>
          <Button className="min-h-11" aria-label={`Attach ${name(first.item)}`} onClick={() => onAttach([first])}>Attach</Button>
          {offers.length > 1 && <Button className="min-h-11" onClick={() => onAttach(offers)}>Attach all {offers.length}</Button>}
        </div>
      )}
    </Card>
  );
}
