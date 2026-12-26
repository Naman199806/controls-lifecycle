"use client";
/** Brief 353: the versions of a line's drawing: who and when, an optional name and note, compare, print, restore. */
import { useState } from "react";
import { Button, Field, Input } from "@/components/ui/primitives";
import { versionTitle } from "./compare-view";
import { TAP } from "./panel";
import type { Version } from "./types";

export const day = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function NameForm({ v, onSave, onCancel }: { v: Version; onSave: (name: string, note: string) => void; onCancel: () => void }) {
  const [name, setName] = useState(v.name ?? ""), [note, setNote] = useState(v.version_note ?? "");
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); onSave(name, note); }}>
      <Field label={`Name of version ${v.version} (optional)`}><Input autoFocus className={TAP} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Note (optional)"><Input className={TAP} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} /></Field>
      <div className="flex gap-2">
        <Button type="submit" className={TAP} variant="primary">Save name</Button>
        <Button className={TAP} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

export default function Versions({ versions, open, onRestore, onName, onCompare, onPrint, busy, editable }: {
  versions: Version[]; open: number | null; busy: boolean; editable: boolean;
  onRestore: (v: number) => void;
  onName: (v: number, name: string, note: string) => void;
  onCompare: (from: number, to: number) => void;
  onPrint: (v: number) => void;
}) {
  const [naming, setNaming] = useState<number | null>(null);
  const current = versions.find((v) => v.current)?.version;
  return (
    <section aria-label="Versions">
      <h3 className="text-sm font-semibold text-ink">Versions</h3>
      <p className="text-xs text-ink-muted">Restoring copies an old version into a new draft</p>
      {versions.length > 1 && (
        <Button className={`mt-2 ${TAP}`} onClick={() => {
          const to = open ?? versions[0].version;
          onCompare(current && current !== to ? current : versions.find((v) => v.version < to)?.version ?? versions[1].version, to);
        }}>Compare versions</Button>
      )}
      {!versions.length ? <p className="py-2 text-sm text-ink-muted">Nothing saved yet.</p> : (
        <ul className="divide-y divide-line">
          {versions.slice(0, 8).map((v) => (
            <li key={v.version} data-version={v.version} className="space-y-1 py-2 text-sm">
              <span className="block font-medium text-ink">
                Version {v.version}{v.current ? ", current" : v.status === "draft" ? ", draft" : ""}{v.version === open ? " (open)" : ""}
              </span>
              {v.name && <span className="block break-words text-ink">{v.name}</span>}
              {v.version_note && <span className="block break-words text-xs text-ink-muted">{v.version_note}</span>}
              <span className="block text-xs text-ink-muted">
                {v.status === "published" && v.published_at
                  ? `Published${v.published_by_name ? ` by ${v.published_by_name}` : ""}, ${day(v.published_at)}`
                  : `Saved${v.created_by_name ? ` by ${v.created_by_name}` : ""}, ${day(v.created_at)}`}
              </span>
              {naming === v.version
                ? <NameForm v={v} onCancel={() => setNaming(null)} onSave={(name, note) => { onName(v.version, name, note); setNaming(null); }} />
                : (
                  <span className="flex flex-wrap gap-1">
                    {editable && v.version !== open && <Button className={TAP} disabled={busy} aria-label={`Restore version ${v.version}`} onClick={() => onRestore(v.version)}>Restore</Button>}
                    {editable && <Button variant="ghost" className={TAP} aria-label={`Name ${versionTitle(v)}`} onClick={() => setNaming(v.version)}>Name</Button>}
                    <Button variant="ghost" className={TAP} aria-label={`Print version ${v.version}`} onClick={() => onPrint(v.version)}>Print</Button>
                  </span>
                )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
