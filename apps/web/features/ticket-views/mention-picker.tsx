"use client";
/** Pick who to @mention with the ticket fields' suggester (brief 222): least loaded first, typing filters. */
import { Combobox, type Option } from "@/components/ui/combobox";
import { suggestMembers } from "../tickets/pickers/rank";
import type { Person, Ticket } from "../tickets/types";

export function MentionPicker({ people, tickets, onPick }: { people: Person[]; tickets: Ticket[]; onPick: (name: string) => void }) {
  const options = (query: string): Option[] => suggestMembers(people, [], tickets, [], query).map((p) => ({ id: p.id, label: p.name, hint: `${p.open} open` }));
  return (
    <div className="w-52">
      <Combobox label="Mention someone" placeholder="@ Mention…" options={options} empty="Nobody matches." onPick={(o) => onPick(o.label)} />
    </div>
  );
}
