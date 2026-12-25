"use client";
/** The line owner renames areas, moves machines between them and approves them (brief 340). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Input, Select } from "@/components/ui/primitives";
import type { Area } from "./areas";

export function AreasEditor({ areas, order, names, onApprove, onClose }: {
  areas: ReadonlyArray<Area>; order: ReadonlyArray<string>; names: ReadonlyMap<string, string>;
  onApprove: (areas: Area[]) => Promise<void>; onClose: () => void;
}) {
  const [titles, setTitles] = useState(() => new Map(areas.map((a) => [a.id, a.name])));
  const [home, setHome] = useState(() => new Map(areas.flatMap((a) => a.machine_ids.map((id) => [id, a.id] as const))));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const members = (areaId: string) => order.filter((id) => home.get(id) === areaId);
  const unnamed = areas.some((a) => members(a.id).length > 0 && !titles.get(a.id)?.trim());

  const approve = async () => {
    setBusy(true);
    setError(null);
    try {
      await onApprove(areas.map((a) => ({ id: a.id, name: titles.get(a.id)!.trim(), machine_ids: members(a.id) })).filter((a) => a.machine_ids.length));
      onClose();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card aria-label="Edit areas" className="mt-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Edit areas</h2>
      <p className="mb-3 text-xs text-ink-muted">Rename an area or move a machine to another one. An area with no machines is dropped. Nothing is sent to the line.</p>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {areas.map((a, n) => (
          <fieldset key={a.id} className="min-w-0">
            <Input aria-label={`Name of area ${n + 1}`} value={titles.get(a.id)} maxLength={60} className="w-full font-semibold"
              onChange={(e) => setTitles(new Map(titles).set(a.id, e.target.value))} />
            <ul className="mt-1 max-h-60 overflow-y-auto">
              {members(a.id).map((id) => (
                <li key={id} className="flex items-center justify-between gap-2 py-1 text-sm text-ink">
                  <span className="min-w-0 break-words">{names.get(id)}</span>
                  <Select aria-label={`Area of ${names.get(id)}`} value={a.id} className="w-32 shrink-0"
                    onChange={(e) => setHome(new Map(home).set(id, e.target.value))}>
                    {areas.map((b) => <option key={b.id} value={b.id}>{titles.get(b.id)}</option>)}
                  </Select>
                </li>
              ))}
            </ul>
          </fieldset>
        ))}
      </div>
      {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" data-write disabled={busy || unnamed} onClick={() => void approve()}>Approve areas</Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </Card>
  );
}
