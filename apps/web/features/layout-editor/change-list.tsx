"use client";
/** Brief 353: the changes between two drawings as a short list in plain words. */
import type { Comparison } from "./compare";

/** A long group shows its first lines and says how many more there are. */
const SHOWN = 8;

export function ChangeList({ changes, first }: { changes: Comparison; first?: boolean }) {
  const groups: [string, { id: string; text: string }[]][] = [
    ["Added", changes.added], ["Moved", changes.moved], ["Removed", changes.removed], ["Changed", changes.altered],
    ["Belts", changes.belts], ["Areas", changes.areas],
  ];
  if (!changes.changed) return <p data-testid="changes" className="text-sm text-ink">Nothing on the drawing changed.</p>;
  return (
    <div data-testid="changes" className="space-y-3">
      {first && <p className="text-sm text-ink">Nothing is published yet, so everything is new.</p>}
      {groups.filter(([, list]) => list.length).map(([title, list]) => (
        <section key={title} aria-label={title}>
          <h3 className="text-sm font-semibold text-ink">{title} ({list.length})</h3>
          <ul className="list-disc pl-5 text-sm text-ink">
            {list.slice(0, SHOWN).map((c, n) => <li key={`${c.id}-${n}`}>{c.text}</li>)}
            {list.length > SHOWN && <li className="text-ink-muted">and {list.length - SHOWN} more</li>}
          </ul>
        </section>
      ))}
      {changes.touches.length > 0 && (
        <section aria-label="What this touches" className="rounded-md border border-line bg-surface-sunken px-3 py-2">
          <h3 className="text-sm font-semibold text-ink">What this touches</h3>
          <ul className="list-disc pl-5 text-sm text-ink">{changes.touches.map((t) => <li key={t}>{t}</li>)}</ul>
        </section>
      )}
    </div>
  );
}
