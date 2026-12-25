"use client";
/** Settings > Permissions (brief 206): who can do what, as one readable table. Defaults are fixed; an admin can only take
 *  a permission away (never add one), and safety rules cannot be removed. Everyone can read it; only admins change it. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { getPermissions, savePermissions } from "./api";
import { cellText, groupByDomain, overridesFromMatrix, roleLabel, toggleCell } from "./logic";
import type { MatrixRow } from "./types";
import { NamedTable } from "@/components/ui/named-table";

export function MatrixView() {
  const { data, error, reload } = useLoad(getPermissions, []);
  // Edits belong to the loaded matrix: a reload (after saving) starts clean again.
  const [edit, setEdit] = useState<{ base: MatrixRow[]; rows: MatrixRow[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  if (error) return <ErrorNotice error={error} />;
  const draft = data ? (edit && edit.base === data.matrix ? edit.rows : data.matrix) : null;
  if (!data || !draft) return <ListSkeleton rows={8} label="Loading permissions" />;
  const admin = data.me.tenant_admin;
  const dirty = JSON.stringify(overridesFromMatrix(draft)) !== JSON.stringify(overridesFromMatrix(data.matrix));
  const groups = groupByDomain(draft, data.domains);

  async function save() {
    setBusy(true); setSaveError(null); setNote(null);
    try { await savePermissions(draft!);
      setEdit(null); setNote("Saved. The change is in the audit trail."); reload(); }
    catch (e) { setSaveError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-sm font-semibold text-ink">Permissions</h2>
          <p className="mt-0.5 text-xs text-ink-muted">Who can do what in this plant. Your role comes from the job an owner or admin gave you, not from the view you pick. Team decides what lands on you.</p>
          <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-ink-muted">{data.rules.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
        {admin ? (
          <div className="flex gap-2">
            <Button onClick={() => { setEdit(null); setNote(null); }} disabled={!dirty || busy}>Undo changes</Button>
            <Button variant="primary" onClick={save} disabled={!dirty || busy}>{busy ? "Saving…" : "Save permissions"}</Button>
          </div>
        ) : <Badge tone="neutral">Only a plant admin can change this</Badge>}
      </div>

      <div className="space-y-4 px-4 py-3">
        {data.me.role && (
          <p className="text-xs text-ink-muted" data-testid="my-permissions">
            You are signed in as <strong className="text-ink">{admin ? "an admin" : roleLabel(data.roles, data.me.role)}</strong>
            {admin ? ": you can do everything below." : `: you can do ${data.me.allowed.length} of ${draft.length} things below.`}
          </p>
        )}
        {note && <Notice tone="success" role="status">{note}</Notice>}
        {saveError != null && <ErrorNotice error={saveError} />}
        {groups.map((g) => (
          <section key={g.id} aria-labelledby={`perm-${g.id}`}>
            <h3 id={`perm-${g.id}`} className="mb-1 text-xs font-semibold text-ink-muted">{g.label}</h3>
            <div className="overflow-x-auto rounded-lg border border-line">
              <NamedTable className="w-full min-w-[40rem] border-collapse text-sm">
                <thead><tr><Th>What</Th>{data.roles.map((r) => <Th key={r.id} className="text-center">{r.label}</Th>)}</tr></thead>
                <tbody>
                  {g.rows.map((row) => (
                    <tr key={row.action} className="last:[&>td]:border-b-0" data-action={row.action}>
                      <Td>{row.label}</Td>
                      {data.roles.map((r) => {
                        const c = row.roles[r.id];
                        const text = `${r.label}: ${cellText(c)}, ${row.label.toLowerCase()}`;
                        return (
                          <Td key={r.id} className="text-center">
                            {admin && c.default && !c.locked ? (
                              <input type="checkbox" checked={c.allowed} aria-label={text} title={cellText(c)}
                                onChange={() => setEdit({ base: data.matrix, rows: toggleCell(draft, row.action, r.id) })} className="h-4 w-4 accent-[var(--accent)]" />
                            ) : (
                              <span aria-label={text} title={cellText(c)} className={c.allowed ? "text-ink" : "text-ink-faint"}>
                                {c.allowed ? (c.locked ? "✓ locked" : "✓") : c.tightened ? "✕" : "–"}
                              </span>
                            )}
                          </Td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </NamedTable>
            </div>
          </section>
        ))}
        <p className="text-xs text-ink-faint">✓ allowed · – not allowed by default · ✕ removed by an admin · locked = safety rule, always kept. Owners and admins can always do everything. Always-admin actions: change permissions, manage links, read the audit trail.</p>
      </div>
    </Card>
  );
}
