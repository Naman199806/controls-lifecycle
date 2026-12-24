"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Field, Select, Skeleton } from "@/components/ui/primitives";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { listUnmatchedWorkOrders, matchWorkOrder } from "./api";
import { answerName } from "@/features/add-files/names-api";
import { formatDate, formatDowntime, provenance, sameAsset } from "./logic";
import type { WorkOrder } from "./types";
import { PartChip } from "@/components/parts/part-chip";

interface MachineOption { id: string; label: string }

/** Every machine as "Plant / Line / Machine" for the manual-match picker. */
async function loadMachineOptions(): Promise<MachineOption[]> {
  const out: MachineOption[] = [];
  for (const p of await listPlants()) {
    for (const l of await listLines(p.id)) {
      for (const m of await listMachines(l.id)) out.push({ id: m.id, label: `${p.name} / ${l.name} / ${m.name}` });
    }
  }
  return out;
}

/** Work orders that matched no machine or device. A person picks the machine; it is kept on re-import. */
export function UnmatchedList({ refreshKey = 0 }: { refreshKey?: number }) {
  const page = useLoad(() => listUnmatchedWorkOrders(), [refreshKey]);
  const machines = useLoad(loadMachineOptions, []);
  const [done, setDone] = useState<Record<string, string>>({});

  const items = page.data?.items.filter((w) => !done[w.id]) ?? null;

  return (
    <Card id="unmatched">
      <CardHeader
        title="Needs review"
        subtitle="Work orders whose asset or part did not match a machine or device. Matching is by exact, normalised, then token name match; ties are never guessed."
      />
      <div className="space-y-3 px-4 py-3">
        {Object.keys(done).length > 0 && (
          <p role="status" className="text-sm text-success">Matched {Object.keys(done).length} work order{Object.keys(done).length === 1 ? "" : "s"}.</p>
        )}
        {page.error != null ? (
          <ErrorNotice error={page.error} />
        ) : items === null ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading work orders to review">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />)}
          </div>
        ) : items.length === 0 ? (
          <EmptyState title="Nothing to review" body="Every imported work order is matched to a machine or device. Rows that cannot be matched after an import show up here." />
        ) : (
          <ul className="space-y-2">
            {items.map((w) => (
              <UnmatchedRow key={w.id} w={w} others={sameAsset(items, w)} machines={machines.data} machinesError={machines.error}
                onMatched={(id, label) => setDone((d) => ({ ...d, [id]: label }))} />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function UnmatchedRow({ w, others, machines, machinesError, onMatched }: {
  w: WorkOrder; others: WorkOrder[]; machines: MachineOption[] | null; machinesError: unknown;
  onMatched: (id: string, label: string) => void;
}) {
  const [all, setAll] = useState(true);
  const [machineId, setMachineId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save() {
    if (!machineId) return;
    setBusy(true); setError(null);
    try {
      const label = machines?.find((m) => m.id === machineId)?.label ?? machineId;
      // Picking the machine is the person's "yes, that is the same one": later files read it too.
      if (w.asset_ref) await answerName("machine", w.asset_ref, machineId, true);
      // This row last: it stays on screen, with the error, if one of the others fails.
      for (const x of [...(all ? others : []), w]) {
        await matchWorkOrder(x.id, { machine_id: machineId });
        onMatched(x.id, label);
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-md border border-line px-3 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm text-ink"><span className="font-mono text-xs">{w.external_id}</span> · {w.description ?? "No description"}</p>
        <span className="text-xs text-ink-faint">{provenance(w)}</span>
      </div>
      <p className="mt-1 text-xs text-ink-muted tabular-nums">
        {formatDate(w.opened_at)} · Asset {w.asset_ref ? <span className="text-ink">{w.asset_ref}</span> : "not given"}
        {w.part_ref && <> · Part <PartChip catalog={w.part_ref} /></>} · Downtime {formatDowntime(w.downtime_minutes)}
      </p>
      {w.match_reason && <p className="mt-1 text-xs text-ink-muted">Why: {w.match_reason}</p>}
      <p className="mt-1 text-xs text-ink-muted">Expected the asset ID or name of one of your machines. Choose it here; the choice is remembered.</p>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="sm:w-80">
          <Field label="Machine">
            <Select value={machineId} onChange={(e) => setMachineId(e.target.value)} disabled={busy || !machines?.length}>
              <option value="">{machines === null && machinesError == null ? "Loading machines…" : machines?.length ? "Choose a machine" : "No machines yet"}</option>
              {machines?.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
            </Select>
          </Field>
        </div>
        <Button onClick={save} disabled={!machineId || busy}>{busy ? "Saving…" : "Confirm match"}</Button>
      </div>
      {others.length > 0 && (
        <label className="mt-2 flex min-h-11 items-center gap-2 text-sm text-ink md:min-h-0">
          <input type="checkbox" className="size-4 accent-accent" checked={all} onChange={(e) => setAll(e.target.checked)} disabled={busy} />
          Also the other {others.length} for asset {w.asset_ref}
        </label>
      )}
      {error != null && <ErrorNotice error={error} className="mt-2" />}
    </li>
  );
}
