"use client";
/** "Add device" for parts with no PLC data (presses, welders, drives). Stored as an observation only. */
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { UNASSIGNED } from "./logic";
import type { ObservationIn } from "./types";

export function AddDeviceForm({ cabinets, initialCabinet, onAdd, onCancel }: {
  cabinets: string[];
  initialCabinet?: string;
  onAdd: (fields: Partial<ObservationIn>) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [catalog, setCatalog] = useState("");
  const [cabinet, setCabinet] = useState(initialCabinet ?? cabinets[0] ?? UNASSIGNED);
  const [newCabinet, setNewCabinet] = useState("");
  const [note, setNote] = useState("");
  const options = [...new Set([...cabinets, UNASSIGNED])];
  const NEW = "__new__";
  const finalCabinet = cabinet === NEW ? newCabinet.trim() : cabinet;
  const ok = catalog.trim() && name.trim() && finalCabinet;

  return (
    <form aria-label="Add device" className="space-y-3 rounded-lg border border-line bg-surface px-4 py-4 shadow-card" onSubmit={(e) => {
      e.preventDefault();
      if (!ok) return;
      onAdd({
        device_name: name.trim(), seen_catalog_number: catalog.trim(),
        cabinet: finalCabinet === UNASSIGNED ? null : finalCabinet, note: note.trim() || null,
      });
    }}>
      <div>
        <h2 className="text-sm font-semibold text-ink">Add device</h2>
        <p className="mt-0.5 text-xs text-ink-muted">For a part that is in the cabinet but not in any PLC file. It is saved as a walkdown observation, not as PLC data.</p>
      </div>
      <Field label="Name or tag on the part">
        <Input autoFocus className="h-12 md:h-10" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} placeholder="Hydraulic pump drive" />
      </Field>
      <Field label="Catalog number" hint="As printed on the nameplate, series included.">
        <Input className="h-12 font-mono md:h-10" autoCapitalize="characters" spellCheck={false} maxLength={120}
          value={catalog} onChange={(e) => setCatalog(e.target.value)} placeholder="25B-D010N104" />
      </Field>
      <Field label="Cabinet or rack">
        <Select className="h-12 md:h-10" value={cabinet} onChange={(e) => setCabinet(e.target.value)}>
          {options.map((c) => <option key={c} value={c}>{c}</option>)}
          <option value={NEW}>New cabinet…</option>
        </Select>
      </Field>
      {cabinet === NEW && (
        <Field label="New cabinet name">
          <Input className="h-12 md:h-10" maxLength={200} value={newCabinet} onChange={(e) => setNewCabinet(e.target.value)} placeholder="MCC-2" />
        </Field>
      )}
      <Field label="Note (optional)">
        <Input className="h-12 md:h-10" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Button onClick={onCancel}>Cancel</Button>
        <Button type="submit" variant="primary" disabled={!ok}>Add device</Button>
      </div>
    </form>
  );
}
