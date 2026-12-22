"use client";
/**
 * Onboarding step 4, "Add your first data": three cards (asset list, PLC project, OEM manual).
 * Each card says what file it needs and where to export it from. Racklore only reads these files;
 * nothing is written back to a CMMS, PLC or MES.
 */
import { useState } from "react";
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, Card, Field, Input, Select, Skeleton, cx } from "@/components/ui/primitives";
import { createMachine, listLines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { UploadView } from "@/features/ingest/upload-view";
import { Notice, UploadIcon } from "@/features/ingest/ui";
import { plantMachines } from "./api";
import { assetImportHref, DATA_SOURCES, manualsHref, type DataSource, type DataSourceId } from "./logic";

export function DataSourceStep({ plantId, lineId, source, onSource, onImported, onReport }: {
  plantId: string | null;
  lineId: string | null;
  source: DataSourceId | null;
  onSource: (s: DataSourceId) => void;
  /** PLC upload finished inside the wizard. */
  onImported: (machineId: string | null) => void;
  /** Go to "Your first report". */
  onReport: () => void;
}) {
  return (
    <div className="space-y-4">
      <Card className="px-4 py-4 sm:px-6 sm:py-5">
        <h2 className="text-base font-semibold text-ink">Add your first data</h2>
        <p className="mt-1 text-sm text-ink-muted">
          Start from whatever the plant already has. One file is enough for a first risk report. Files are read, never written back.
        </p>
        <div role="radiogroup" aria-label="What to start from" className="mt-4 grid gap-2 md:grid-cols-3">
          {DATA_SOURCES.map((s) => (
            <SourceCard key={s.id} source={s} selected={source === s.id} onSelect={() => onSource(s.id)} />
          ))}
        </div>
        <p className="mt-3 text-xs text-ink-muted">
          On the floor with a phone? <Link href={plantId && lineId ? `/capture?plant=${encodeURIComponent(plantId)}&line=${encodeURIComponent(lineId)}` : "/capture"} className="font-medium text-accent-strong underline underline-offset-2">Photograph a nameplate</Link> instead.
        </p>
      </Card>

      {source === "assets" && <AssetPanel plantId={plantId} onReport={onReport} />}
      {source === "plc" && (
        <div className="space-y-2">
          <UploadView
            embedded
            initialTarget={{ plantId: plantId ?? "", lineId: lineId ?? "", machineId: lineId ? "__new" : "" }}
            onImported={(o) => onImported(o.machine?.id ?? null)}
            doneAction={() => <Button variant="primary" className="h-10" onClick={onReport}>See your first report</Button>}
          />
          <p className="text-xs text-ink-faint">Several files? The <Link href="/upload" className="font-medium text-accent-strong underline underline-offset-2">upload page</Link> takes one file per machine.</p>
        </div>
      )}
      {source === "manual" && <ManualPanel plantId={plantId} lineId={lineId} onReport={onReport} />}
    </div>
  );
}

function SourceCard({ source, selected, onSelect }: { source: DataSource; selected: boolean; onSelect: () => void }) {
  return (
    <button
      type="button" role="radio" aria-checked={selected} onClick={onSelect}
      data-source={source.id}
      className={cx(
        "flex min-h-40 flex-col items-start gap-2 rounded-lg border px-3 py-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
        selected ? "border-accent bg-accent-soft" : "border-line-strong bg-surface hover:bg-surface-sunken",
      )}
    >
      <span className="flex items-center gap-2">
        <SourceIcon id={source.id} className={cx("size-5 shrink-0", selected ? "text-accent-strong" : "text-ink-muted")} />
        <span className="text-sm font-semibold text-ink">{source.title}</span>
      </span>
      <span className="text-xs text-ink-muted">{source.body}</span>
      <span className="mt-auto text-xs text-ink"><span className="font-medium">Needs:</span> {source.file}</span>
      <span className="text-xs text-ink-faint">From {source.exportFrom.map((e) => e.system).join(", ")}</span>
    </button>
  );
}

function ExportList({ source }: { source: DataSource }) {
  return (
    <ul className="grid gap-2 sm:grid-cols-3" aria-label={`Where to export: ${source.title}`}>
      {source.exportFrom.map((e) => (
        <li key={e.system} className="rounded-md border border-line px-3 py-2">
          <p className="text-sm font-semibold text-ink">{e.system}</p>
          <p className="mt-0.5 text-xs text-ink-muted">{e.how}</p>
        </li>
      ))}
    </ul>
  );
}

function ReportLink({ onReport, label = "I have imported it, show my report" }: { onReport: () => void; label?: string }) {
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:items-center sm:justify-between">
      <p className="text-xs text-ink-muted">Come back to this page when the import finishes. Your progress is kept.</p>
      <Button className="h-10" onClick={onReport}>{label}</Button>
    </div>
  );
}

function AssetPanel({ plantId, onReport }: { plantId: string | null; onReport: () => void }) {
  const source = DATA_SOURCES[0];
  return (
    <Card className="space-y-3 px-4 py-4 sm:px-6">
      <div>
        <h3 className="text-sm font-semibold text-ink">Import an asset list</h3>
        <p className="mt-1 text-sm text-ink-muted">
          The import page previews every row, maps columns and links each asset to the catalog. Nothing is saved until you confirm.
          {plantId ? " Your new plant is already selected." : ""}
        </p>
      </div>
      <ExportList source={source} />
      <ButtonLink href={assetImportHref(plantId)} variant="primary" className="h-11 w-full sm:w-auto">Open asset list import</ButtonLink>
      <ReportLink onReport={onReport} />
    </Card>
  );
}

const NEW = "__new";

function ManualPanel({ plantId, lineId, onReport }: { plantId: string | null; lineId: string | null; onReport: () => void }) {
  const source = DATA_SOURCES[2];
  const machines = useLoad(async () => (plantId ? plantMachines(plantId) : []), [plantId]);
  const lines = useLoad(async () => (plantId ? listLines(plantId) : []), [plantId]);
  const [choice, setChoice] = useState<string>("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<string | null>(null);

  const list = machines.data ?? [];
  const picked = choice || (list.length ? list[0].id : NEW);
  const targetLine = lineId ?? lines.data?.[0]?.id ?? null;
  const machineId = created ?? (picked !== NEW ? picked : null);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!targetLine || !name.trim()) return;
    setBusy(true); setError(null);
    try {
      const m = await createMachine(targetLine, { name: name.trim() });
      setCreated(m.id); setChoice(m.id); machines.reload();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <Card className="space-y-3 px-4 py-4 sm:px-6">
      <div>
        <h3 className="text-sm font-semibold text-ink">Read parts from an OEM manual</h3>
        <p className="mt-1 text-sm text-ink-muted">Pick the machine the manual belongs to, then upload the PDF on its Manuals tab. Parts tables are read by fixed rules; with AI on it also suggests parts from other lines. A person confirms each one.</p>
      </div>
      <ExportList source={source} />
      {!plantId ? (
        <Notice tone="neutral">Add a plant and line first (step 2), so the manual has a machine to belong to.</Notice>
      ) : machines.error != null ? (
        <ErrorNotice error={machines.error} />
      ) : machines.data == null ? (
        <Skeleton className="h-10 w-full" />
      ) : (
        <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
          <Field label="Machine">
            <Select value={created ?? picked} onChange={(e) => { setChoice(e.target.value); setCreated(null); }} disabled={busy}>
              {list.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              <option value={NEW}>New machine…</option>
            </Select>
          </Field>
          {!created && picked === NEW && (
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <Field label="New machine name">
                  <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Palletizer 2" />
                </Field>
              </div>
              <Button type="submit" className="shrink-0" disabled={busy || !name.trim() || !targetLine}>{busy ? "Creating…" : "Create machine"}</Button>
            </div>
          )}
        </form>
      )}
      {error != null && <ErrorNotice error={error} />}
      {machineId && (
        <ButtonLink href={manualsHref(machineId)} variant="primary" className="h-11 w-full sm:w-auto">Open the Manuals tab</ButtonLink>
      )}
      <ReportLink onReport={onReport} />
    </Card>
  );
}

function SourceIcon({ id, className }: { id: DataSourceId; className?: string }) {
  if (id === "plc") return <UploadIcon className={className} />;
  if (id === "assets") {
    return (
      <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
        <path d="M4 5h16M4 10h16M4 15h16M4 20h10" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
      <path d="M6 3h9l4 4v14H6z M15 3v4h4 M9 12h7M9 16h7" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
