"use client";
/** Input checks for one line (brief 153): the line's imports with their flagged rows (keep / fix / exclude), and
 *  the before-save check every stop, reading or count form uses, to try here. Fixed rules flag; a person decides;
 *  nothing is blocked. Read-only toward plant systems. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { listMachines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { listImports } from "./api";
import { ImportFlagsPanel } from "./import-flags";
import { InputCheckNotice, useBeforeSaveCheck } from "./input-check-notice";
import { importTitle } from "./logic";
import { SAMPLE_MACHINE, SAMPLE_STOP_MINUTES } from "./mock";
import type { InputCheckImportKind } from "./types";

/** `initial`: "kind:import_id" from the link an import result offers ("Review flagged rows"). */
export function InputChecksView({ lineId, initial }: { lineId: string; initial?: string | null }) {
  const list = useLoad(() => listImports(lineId), [lineId]);
  const items = list.data?.items ?? null;
  const error = list.error;
  const [chosen, setPicked] = useState<{ kind: InputCheckImportKind; id: string } | null>(() => parsePick(initial));
  const picked = chosen ?? (items?.[0] ? { kind: items[0].kind, id: items[0].import_id } : null);

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)] lg:grid-rows-[auto_1fr]">
      <div className="space-y-4 lg:col-start-1 lg:row-start-1">
        <Card>
          <CardHeader title="Imports on this line" subtitle="Stop and count tables, MES files, work orders, process data" />
          {error !== null ? <div className="p-4"><ErrorNotice error={error} /></div>
            : items === null ? <div className="space-y-2 p-4" aria-busy="true">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
            : items.length === 0 ? (
              <div className="p-4"><EmptyState title="No imports yet" body="Bring a stop log, work orders or production counts for this line; their unusual rows show up here." /></div>
            ) : (
              <ul className="divide-y divide-line">
                {items.map((i) => {
                  const on = picked?.id === i.import_id;
                  return (
                    <li key={`${i.kind}-${i.import_id}`}>
                      <button type="button" onClick={() => setPicked({ kind: i.kind, id: i.import_id })} aria-current={on ? "true" : undefined}
                        className={cx("flex min-h-10 w-full items-center justify-between gap-3 px-4 py-2.5 text-left text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                          on ? "bg-accent-soft" : "hover:bg-surface-sunken")}>
                        <span className="min-w-0">
                          <span className="block truncate font-medium text-ink">{i.filename}</span>
                          <span className="block text-xs text-ink-muted">{importTitle(i.detail)} · {new Date(i.created_at).toISOString().slice(0, 10)}</span>
                        </span>
                        <Badge>{i.rows} rows</Badge>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
        </Card>
      </div>
      <div className="min-w-0 lg:col-start-2 lg:row-span-2 lg:row-start-1">
        {picked ? <ImportFlagsPanel lineId={lineId} kind={picked.kind} importId={picked.id} />
          : items !== null && <EmptyState title="Pick an import" body="Its flagged rows show here, each with the rule and the numbers." />}
      </div>
      <div className="lg:col-start-1 lg:row-start-2">
        <BeforeSaveDemo lineId={lineId} />
      </div>
    </div>
  );
}

function parsePick(s?: string | null): { kind: InputCheckImportKind; id: string } | null {
  const [kind, id] = (s ?? "").split(":");
  return id && (kind === "mes" || kind === "work_orders" || kind === "process") ? { kind, id } : null;
}

/** The check a stop form runs before it saves. This card saves nothing: it shows what the forms show. */
function BeforeSaveDemo({ lineId }: { lineId: string }) {
  const loaded = useLoad(() => listMachines(lineId), [lineId]);
  const sample = API_CONFIGURED ? [] : [{ id: "sample", name: SAMPLE_MACHINE }];
  const got = (loaded.data ?? []).map((m) => ({ id: m.id, name: m.name }));
  const machines = got.length ? got : loaded.data || loaded.error ? sample : [];
  const [machineId, setMachineId] = useState("");
  const [start, setStart] = useState("2026-11-05T06:00");
  const [minutes, setMinutes] = useState(String(SAMPLE_STOP_MINUTES));
  const [done, setDone] = useState<string | null>(null);
  const check = useBeforeSaveCheck(lineId);

  const mins = Number(minutes);
  const valid = Number.isFinite(mins) && minutes.trim() !== "" && !!start;

  async function submit() {
    if (!valid) return;
    setDone(null);
    const mid = machineId || machines[0]?.id;
    await check.submit({
      stops: [{ ref: "form", machine_id: mid && mid !== "sample" ? mid : null, start: new Date(`${start}:00Z`).toISOString(), minutes: mins }],
    }, () => setDone("Nothing looks unusual. A real form saves now."));
  }

  return (
    <Card>
      <CardHeader title="Before saving" subtitle="Forms that log stops, readings or counts run this check first" />
      <form className="space-y-3 px-4 py-3" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="Machine">
          <Select value={machineId || machines[0]?.id || ""} onChange={(e) => setMachineId(e.target.value)} disabled={!machines.length}>
            {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Stop started (UTC)"><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="Duration (min)"><Input inputMode="decimal" value={minutes} onChange={(e) => setMinutes(e.target.value)} /></Field>
        </div>
        {check.phase === "flagged" ? (
          <InputCheckNotice flags={check.flags} onFix={check.fixIt}
            onSaveAnyway={() => check.saveAnyway().then(() => setDone("Saved as typed. A real form saves now; the row can still be reviewed later."))} />
        ) : (
          <Button type="submit" variant="primary" disabled={!valid || check.phase === "checking"}>
            {check.phase === "checking" ? "Checking" : "Check and save"}
          </Button>
        )}
        {done && <p role="status" className="text-xs text-ink-muted">{done}</p>}
        <p className="text-xs text-ink-faint">This card saves nothing. It shows the check the stop, reading and count forms run.</p>
      </form>
    </Card>
  );
}
