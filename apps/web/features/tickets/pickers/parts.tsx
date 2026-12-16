"use client";
import { useState } from "react";
import { Combobox, type Option } from "@/components/ui/combobox";
import { Button, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { bookApi } from "@/features/spares/book-api";
import { usePlaces } from "../store";
import { useMachineParts, usePlantId } from "./data";
import { suggestParts, type PartChoice } from "./rank";
import type { PickerProps } from "./shared";

/** Parts from this machine's list first, then the line's; reserving uses brief 198's reserve, under this ticket's number. */
export function PartsPicker({ t, run, canEdit }: PickerProps) {
  const places = usePlaces();
  const plantId = usePlantId();
  const [wanted, setWanted] = useState(false);
  const [picked, setPicked] = useState<PartChoice | null>(null);
  const [qty, setQty] = useState("1");
  const [error, setError] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const machine = t.machine_id ? { id: t.machine_id, name: t.machine_name ?? "this machine" } : null;
  const others = (places.data ?? []).filter((p) => p.line_id === t.line_id && p.machine_id !== t.machine_id).map((p) => ({ id: p.machine_id, name: p.machine }));
  const parts = useMachineParts(wanted, plantId, machine, others);
  const reserved = useLoad(async () => (await bookApi.orderReservations(t.number)).filter((r) => r.status === "reserved" && (!plantId || r.plant_id === plantId)), [t.number, plantId]);

  const options = (query: string): Option[] => suggestParts(parts.data?.own ?? [], parts.data?.line ?? [], query).map((p) => ({
    id: p.catalog_number, label: [p.catalog_number, p.description].filter(Boolean).join(" · "),
    detail: [p.here ? "On this machine" : `Used on ${p.machine_name}`, p.bin ? `bin ${p.bin}` : null].filter(Boolean).join(" · "), hint: p.stock,
  }));
  const done = () => { reserved.reload(); parts.reload(); };
  const reserve = async () => {
    if (!picked?.stock_id) return;
    try {
      await bookApi.reserve(picked.stock_id, t.number, Number(qty));
      setPicked(null); setQty("1"); setError(""); done();
    } catch (e) { setError(e instanceof Error ? e.message : "That did not work."); }
  };

  return (
    <>
      {(reserved.data?.length ?? 0) > 0 && (
        <ul aria-label="Reserved parts" className="space-y-1 text-sm">
          {reserved.data!.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-2">
              <span>{r.qty} × {r.catalog_number}{r.bin && <span className="text-ink-muted"> · bin {r.bin}</span>}</span>
              {canEdit && <Button size="sm" variant="ghost" aria-label={`Release ${r.catalog_number}`} onClick={() => void bookApi.release(r.id).then(done, (e) => setError(e instanceof Error ? e.message : "That did not work."))}>Release</Button>}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (machine ? (
        <Combobox label="Reserve a part" placeholder="Search this machine's parts" options={options} onOpen={() => setWanted(true)}
          empty={parts.error ? "Could not load the parts." : parts.data === null ? "Loading parts…" : "No parts listed for this machine or line. Add them under Spares."}
          onPick={(o) => { setPicked(suggestParts(parts.data?.own ?? [], parts.data?.line ?? [], o.id).find((p) => p.catalog_number === o.id) ?? null); setError(""); }} />
      ) : <p className="text-xs text-ink-muted">Pick a machine to see its parts.</p>)}
      {picked && (
        <form aria-label="Reserve" className="space-y-2 rounded-md bg-surface-sunken p-2" onSubmit={(e) => { e.preventDefault(); void reserve(); }}>
          <p className="text-sm">{picked.catalog_number} · <strong className={picked.available === null || picked.available < Math.max(1, picked.min_qty) ? "text-danger" : ""}>{picked.stock}</strong>{picked.bin && ` · bin ${picked.bin}`}</p>
          <div className="flex gap-2">
            <Input aria-label="Quantity to reserve" type="number" min={1} inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} className="w-20" />
            <Button type="submit" variant="primary" disabled={!picked.stock_id || !picked.available}>Reserve</Button>
            <Button variant="ghost" onClick={() => setPicked(null)}>Cancel</Button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      <Input aria-label="Parts note" value={note ?? t.parts_note} maxLength={1000} disabled={!canEdit} placeholder="Note about parts"
        onChange={(e) => setNote(e.target.value)} onBlur={() => { if (note !== null && note !== t.parts_note) run({ kind: "parts", to: note }); setNote(null); }}
        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
    </>
  );
}
