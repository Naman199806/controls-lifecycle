"use client";
import Link from "next/link";
import { useState } from "react";
import { Combobox, type Option } from "@/components/ui/combobox";
import { Field, Select } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { LINK_LABEL, STATUS_LABEL } from "../logic";
import { LINK_KINDS, type LinkKind, type TicketLink } from "../types";
import { useRecentStops, type Stop } from "./data";
import { suggestStops, suggestTickets } from "./rank";
import { REMOVE, whenShort, type PickerProps } from "./shared";

const stopLabel = (s: Stop) => [`Stop ${whenShort(s.started_at)}`, s.minutes === null ? "still running" : `${Math.round(s.minutes)} min`, s.fault_code, s.reason].filter(Boolean).join(" · ");

export function LinksPicker({ t, all, run, canEdit }: PickerProps) {
  const [kind, setKind] = useState<LinkKind>("related");
  const stops = useRecentStops(t.machine_id);
  const linked = t.links.map((l) => l.ref);
  const add = (link: Omit<TicketLink, "id" | "kind">) => run({ kind: "link", link: { id: crypto.randomUUID(), kind, ...link } });

  const tickets = (query: string): Option[] => suggestTickets(all, t.id, linked, t, query)
    .map((x) => ({ id: x.id, label: `${x.number} ${x.title}`, detail: [STATUS_LABEL[x.status], x.machine_name].filter(Boolean).join(" · ") }));
  const stopOptions = (query: string): Option[] => suggestStops(stops.data ?? [], linked, query, new Date())
    .map((s) => ({ id: s.id, label: stopLabel(s), detail: s.reason || s.fault_code ? undefined : "No reason given yet" }));

  return (
    <>
      <ul className="space-y-1 text-sm" aria-label="Linked">
        {t.links.map((l) => (
          <li key={l.id} className="flex items-start justify-between gap-2">
            <span><span className="text-ink-muted">{LINK_LABEL[l.kind]}</span> {l.href ? <Link className="text-accent-strong hover:underline" href={l.href}>{l.label}</Link> : l.label}</span>
            {canEdit && <button type="button" aria-label={`Remove link ${l.label}`} className={REMOVE} onClick={() => run({ kind: "unlink", id: l.id })}>×</button>}
          </li>
        ))}
        {t.links.length === 0 && <li className="text-xs text-ink-muted">Nothing linked.</li>}
      </ul>
      {canEdit && (
        <div className="space-y-2">
          <Field label="Relation">
            <Select aria-label="How it is linked" value={kind} onChange={(e) => setKind(e.target.value as LinkKind)}>
              {LINK_KINDS.map((k) => <option key={k} value={k}>{LINK_LABEL[k]}</option>)}
            </Select>
          </Field>
          <Combobox label="Link a ticket" placeholder="Link a ticket: #10 or words" options={tickets} empty="No ticket matches."
            onPick={(o) => add({ target: "ticket", ref: o.id, label: o.label.slice(0, 200), href: `/tickets/${encodeURIComponent(o.id)}` })} />
          {t.machine_id ? (
            <>
              <Combobox label="Link a stop or alarm" placeholder="Link a stop or alarm" options={stopOptions}
                empty={stops.error ? "Could not load the stops." : stops.data === null ? "Loading stops…" : "No stops on this machine in the last 7 days."}
                onPick={(o) => add({ target: "stop", ref: o.id, label: o.label.slice(0, 200), href: `/machines/${encodeURIComponent(t.machine_id!)}` })} />
              {!API_CONFIGURED && <p className="text-xs text-ink-faint">Sample stops.</p>}
            </>
          ) : <p className="text-xs text-ink-muted">Pick a machine to link one of its stops.</p>}
        </div>
      )}
    </>
  );
}
