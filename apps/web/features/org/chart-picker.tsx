"use client";
/** A searchable list for "Move to…" and "Add dotted line…": the non-drag way to do everything a drag does (brief 247). */
import { useState } from "react";
import { Button, Input } from "@/components/ui/primitives";
import { Dialog } from "@/features/tenants/settings-ui";

export type PickOption = { id: string; name: string; hint?: string; disabled?: string };

/** `custom` offers what was typed as one more choice (an area is only a name). */
export function ChartPicker({ title, description, options, custom, onPick, onClose }: {
  title: string; description?: string; options: PickOption[]; custom?: (typed: string) => PickOption; onPick: (o: PickOption) => void; onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const shown = [...options.filter((o) => !needle || `${o.name} ${o.hint ?? ""}`.toLowerCase().includes(needle)).slice(0, 60),
    ...(custom && q.trim() ? [custom(q.trim())] : [])];
  return (
    <Dialog open onClose={onClose} title={title} description={description}
      footer={<Button variant="secondary" onClick={onClose}>Cancel</Button>}>
      <Input aria-label="Search" autoFocus value={q} placeholder="Type a name, title or line" onChange={(e) => setQ(e.target.value)} />
      <ul aria-label="Choices" className="mt-2 max-h-64 space-y-1 overflow-y-auto">
        {shown.map((o) => (
          <li key={o.id}>
            <button type="button" disabled={Boolean(o.disabled)} onClick={() => onPick(o)}
              className="flex min-h-10 w-full flex-col rounded-md border border-line px-3 py-1.5 text-left hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-60">
              <span className="text-sm font-medium text-ink">{o.name}</span>
              {(o.hint || o.disabled) && <span className="text-xs text-ink-muted">{o.disabled ?? o.hint}</span>}
            </button>
          </li>
        ))}
        {shown.length === 0 && <li className="px-1 py-2 text-xs text-ink-muted">Nothing matches.</li>}
      </ul>
    </Dialog>
  );
}
