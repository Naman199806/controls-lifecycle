"use client";
/** Machine › 3D model › Shape (brief 338): what a machine without its own model is drawn as. The rule suggests one from
 *  its type and name; the line owner can choose another. Saved with who and when. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Field, Select } from "@/components/ui/primitives";
import { Needs } from "@/features/write-access/needs";
import { useLoad } from "../plants/use-load";
import { SHAPE_LABELS, suggestShape, type ShapeChoice } from "./shape";
import { listShapes, saveShape, type ShapeRow } from "./shape-api";

const when = (iso: string) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

export function ShapeField({ machineId, name, modelled }: { machineId: string; name: string; modelled: boolean }) {
  const loaded = useLoad(async () => (await listShapes([machineId])).find((r) => r.machine_id === machineId) ?? null, [machineId]);
  const [saved, setSaved] = useState<ShapeRow | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const row = saved?.machine_id === machineId ? saved : loaded.data;

  if (loaded.error != null) return <ErrorNotice error={loaded.error} className="mt-3" />;
  if (!row) return null;
  const suggested = SHAPE_LABELS[suggestShape(name, row.category) ?? "block"].toLowerCase();

  const choose = async (shape: ShapeChoice | null) => {
    setBusy(true);
    setError(null);
    try {
      setSaved(await saveShape(machineId, shape));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-shape-field className="mt-3 max-w-xs border-t border-line pt-3">
      <Needs action="plant_settings.lines" block>
        <Field label="Shape in the 3D view">
          <Select data-write value={row.shape ?? ""} disabled={busy} onChange={(e) => void choose((e.target.value || null) as ShapeChoice | null)}>
            <option value="">Suggested: {suggested}</option>
            {Object.entries(SHAPE_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select>
        </Field>
      </Needs>
      <p role="status" className="mt-1 text-xs text-ink-muted">
        {row.set_at
          ? `${row.shape ? "Chosen" : "Given back to the suggestion"} by ${row.set_by_name ?? "someone no longer here"} on ${when(row.set_at)}.`
          : "Nobody has changed it."}
        {modelled && " The uploaded model is drawn instead."}
      </p>
      {error != null && <ErrorNotice error={error} className="mt-2" />}
    </div>
  );
}
