"use client";
import { Combobox, type Option } from "@/components/ui/combobox";
import { Button } from "@/components/ui/primitives";
import { usePlaces } from "../store";
import { suggestPlaces } from "./rank";
import type { PickerProps } from "./shared";

export function PlacePicker({ t, all, run, canEdit }: PickerProps) {
  const places = usePlaces();
  const list = places.data ?? [];
  const options = (query: string): Option[] => suggestPlaces(list, all, t.line_id, t.machine_id, query).map((p) => ({ id: p.machine_id, label: p.machine, detail: p.line }));
  return (
    <>
      <p className="text-sm" data-testid="place">{t.machine_id ? `${t.machine_name ?? "Machine"} · ${t.line_name ?? "no line"}` : t.line_name ? `${t.line_name}, not tied to a machine` : "Not tied to a machine"}</p>
      {canEdit && (
        <>
          <Combobox label="Machine" placeholder="Search machines or lines" options={options} empty={places.data ? "No machine matches." : "Loading machines…"}
            onPick={(o) => { const p = list.find((x) => x.machine_id === o.id); if (p) run({ kind: "place", machine_id: p.machine_id, machine_name: p.machine, line_id: p.line_id, line_name: p.line }); }} />
          {t.machine_id && <Button size="sm" variant="ghost" onClick={() => run({ kind: "place", machine_id: null, machine_name: null, line_id: t.line_id, line_name: t.line_name })}>Untie from the machine</Button>}
        </>
      )}
    </>
  );
}
