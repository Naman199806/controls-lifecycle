"use client";
/**
 * Plant > line > machine picker used by /upload, onboarding step 3 and /capture.
 * Uses the existing plant services (API or offline mock db); "New machine" creates one on save.
 */
import { useState } from "react";
import { ButtonLink, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { createMachine, listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Machine, Plant } from "@/lib/types";

export const NEW_MACHINE = "__new";
export const PREVIEW_ONLY = "__preview";

export interface TargetChoice {
  plantId: string;
  lineId: string;
  /** A machine id, NEW_MACHINE or PREVIEW_ONLY. Empty means "pick the default". */
  machineId: string;
  newMachineName: string;
}

export interface ResolvedTarget {
  plant: Plant | null;
  line: Line | null;
  /** The existing machine, or null when a new one will be created or nothing is saved. */
  machine: Machine | null;
  mode: "existing" | "new" | "preview";
  newMachineName: string;
}

/** Holds the choice and loads the three lists. Defaults fall to the first plant and line. */
export function useTargetPicker(initial: Partial<TargetChoice> = {}, opts: { allowPreview?: boolean } = {}) {
  const [choice, setChoice] = useState<TargetChoice>({ plantId: "", lineId: "", machineId: "", newMachineName: "", ...initial });
  const plants = useLoad(() => listPlants(), []);
  const plant = plants.data?.find((p) => p.id === choice.plantId) ?? plants.data?.[0] ?? null;
  const linesLoad = useLoad(async () => (plant ? listLines(plant.id) : []), [plant?.id ?? null]);
  // useLoad keeps the previous list while the next one loads: drop rows that belong to another parent.
  const lines = { ...linesLoad, data: linesLoad.data?.filter((l) => l.plant_id === plant?.id) ?? null };
  const line = lines.data?.find((l) => l.id === choice.lineId) ?? lines.data?.[0] ?? null;
  const machinesLoad = useLoad(async () => (line ? listMachines(line.id) : []), [line?.id ?? null]);
  const machines = { ...machinesLoad, data: machinesLoad.data?.filter((m) => m.line_id === line?.id) ?? null };

  const canSave = !!line;
  const fallback = canSave ? NEW_MACHINE : opts.allowPreview ? PREVIEW_ONLY : "";
  const picked = choice.machineId === PREVIEW_ONLY ? (opts.allowPreview ? PREVIEW_ONLY : fallback)
    : choice.machineId === NEW_MACHINE ? (canSave ? NEW_MACHINE : fallback)
    : machines.data?.find((m) => m.id === choice.machineId) ? choice.machineId
    : choice.machineId === "" && machines.data?.length ? machines.data[0].id
    : fallback;
  const machine = machines.data?.find((m) => m.id === picked) ?? null;

  const resolved: ResolvedTarget = {
    plant, line, machine,
    mode: machine ? "existing" : picked === NEW_MACHINE ? "new" : "preview",
    newMachineName: choice.newMachineName.trim(),
  };
  const loading = plants.data == null || (plant != null && lines.data == null) || (line != null && machines.data == null);
  const ready = !loading && plants.error == null && lines.error == null && machines.error == null
    && (resolved.mode !== "preview" || !!opts.allowPreview);

  return {
    choice, setChoice, plants, lines, machines, resolved, picked, ready, allowPreview: !!opts.allowPreview,
    reloadMachines: machines.reload,
  };
}

export type TargetPicker = ReturnType<typeof useTargetPicker>;

/** Turns the choice into a machine, creating it when "New machine" is picked. Null = preview only. */
export async function resolveMachine(t: ResolvedTarget, fallbackName: string): Promise<Machine | null> {
  if (t.mode === "existing") return t.machine;
  if (t.mode === "new" && t.line) return createMachine(t.line.id, { name: t.newMachineName || fallbackName });
  return null;
}

export function TargetFields({ picker, newNameHint = "Defaults to the file name." }: { picker: TargetPicker; newNameHint?: string }) {
  const { choice, setChoice, plants, lines, machines, resolved, picked, allowPreview } = picker;
  const set = (patch: Partial<TargetChoice>) => setChoice((c) => ({ ...c, ...patch }));

  if (plants.error != null) return <ErrorNotice error={plants.error} />;
  if (plants.data == null) {
    return (
      <div className="grid gap-3 sm:grid-cols-3" aria-busy="true" aria-label="Loading plants">
        {[0, 1, 2].map((i) => <div key={i}><Skeleton className="mb-1.5 h-3 w-16" /><Skeleton className="h-10 w-full" /></div>)}
      </div>
    );
  }
  if (plants.data.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-line-strong bg-surface px-4 py-5 text-center">
        <p className="text-sm font-semibold text-ink">No plants yet</p>
        <p className="mx-auto mt-1 max-w-md text-sm text-ink-muted">
          Devices are saved to a machine on a line in a plant. Add a plant first{allowPreview ? ", or upload now to preview the file without saving it" : ""}.
        </p>
        <div className="mt-3 flex justify-center"><ButtonLink href="/plants" size="sm">Add a plant</ButtonLink></div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Plant">
          <Select className="h-10" value={resolved.plant?.id ?? ""} onChange={(e) => set({ plantId: e.target.value, lineId: "", machineId: "" })}>
            {plants.data.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </Field>
        <Field label="Line">
          {lines.error != null ? <ErrorNotice error={lines.error} />
            : lines.data == null ? <Skeleton className="h-10 w-full" />
            : lines.data.length === 0 ? (
              <p className="flex h-10 items-center rounded-md border border-dashed border-line-strong px-3 text-xs text-ink-muted">
                No lines in this plant yet.
              </p>
            ) : (
              <Select className="h-10" value={resolved.line?.id ?? ""} onChange={(e) => set({ lineId: e.target.value, machineId: "" })}>
                {lines.data.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </Select>
            )}
        </Field>
        <Field label="Machine">
          {machines.error != null ? <ErrorNotice error={machines.error} />
            : resolved.line && machines.data == null ? <Skeleton className="h-10 w-full" />
            : (
              <Select className="h-10" value={picked} onChange={(e) => set({ machineId: e.target.value })}>
                {(machines.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                {resolved.line && <option value={NEW_MACHINE}>New machine…</option>}
                {allowPreview && <option value={PREVIEW_ONLY}>Don&apos;t save, preview only</option>}
              </Select>
            )}
        </Field>
      </div>
      {resolved.mode === "new" && (
        <Field label="New machine name" hint={newNameHint}>
          <Input className="h-10" maxLength={200} value={choice.newMachineName} onChange={(e) => set({ newMachineName: e.target.value })} placeholder="Filler PLC cell" />
        </Field>
      )}
      {resolved.line && machines.data?.length === 0 && resolved.mode === "new" && (
        <p className="text-xs text-ink-muted">This line has no machines yet. A new one is created when you save.</p>
      )}
      {resolved.mode === "preview" && (
        <p className="text-xs text-ink-muted">Preview only: devices show in Installed base for this session and are not saved to a machine.</p>
      )}
    </div>
  );
}
