"use client";
/** The checks, shown while drawing: what stops publishing first, then advice. Pressing one picks what it is about. */
import { useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import type { Check } from "./logic";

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
