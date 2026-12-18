"use client";
/** The list, CSV import, Org health and departments tabs of Settings > Org (brief 223). */
import { useMemo, useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Button, Input, Table, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { applyImport, getHealth, previewImport, setDepartment } from "./api";
import { CSV_TEMPLATE, LEVEL_LABEL, personName } from "./logic";
import type { ImportPreview, OrgView, PositionView } from "./types";

export function OrgList({ view, onOpen }: { view: OrgView; onOpen: (p: PositionView) => void }) {
  const dept = useMemo(() => new Map(view.departments.map((d) => [d.id, d.name])), [view.departments]);
  const plant = useMemo(() => new Map(view.targets.plants.map((p) => [p.id, p.name])), [view.targets.plants]);
  const columns = useMemo<Column<PositionView>[]>(() => [
    { id: "person", header: "Person", pinned: true, phone: 1, value: (p) => personName(p), searchText: (p) => `${p.email ?? ""}`,
      cell: (p) => <button type="button" className="min-h-9 text-left font-medium text-ink underline-offset-2 hover:underline" onClick={() => onOpen(p)}>{personName(p)}</button> },
    { id: "title", header: "Title", phone: 2, value: (p) => p.title },
    { id: "department", header: "Department", phone: 3, filter: "select", value: (p) => dept.get(p.department_id ?? "") ?? "Not set" },
    { id: "plant", header: "Plant", filter: "select", value: (p) => plant.get(p.plant_id ?? "") ?? "Company" },
    { id: "level", header: "Level", filter: "select", value: (p) => LEVEL_LABEL[p.level] },
    { id: "manager", header: "Reports to", value: (p) => p.manager_name ?? "" },
  ], [dept, plant, onOpen]);
  return (
    <DataTable<PositionView> tableId="org-people" label="People" noun={{ one: "person", many: "people" }} columns={columns} rows={view.positions}
      rowId={(p) => p.id} onRowOpen={onOpen} defaultSort={{ id: "person", dir: "asc" }} emptyText={{ title: "No people yet" }} />
  );
}

export function ImportPanel({ onApplied }: { onApplied: (message: string) => void }) {
  const [csv, setCsv] = useState("");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const edit = (text: string) => { setCsv(text); setPreview(null); setError(null); };

  async function run(work: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await work(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">
        Columns: email, title, department, plant, manager_email and, if you like, dotted_line (line:Filler line 1; project:Cap launch),
        name and level. Nothing is written until you apply a preview with no errors.
      </p>
      <input type="file" accept=".csv,text/csv" aria-label="CSV file" className="block text-sm"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void f.text().then(edit); }} />
      <textarea aria-label="CSV rows" value={csv} onChange={(e) => edit(e.target.value)} rows={8} placeholder={CSV_TEMPLATE}
        className="w-full rounded-md border border-line-strong bg-surface p-2 font-mono text-xs text-ink" />
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => run(async () => setPreview(await previewImport(csv)))} disabled={busy || !csv.trim()}>Preview</Button>
        <Button variant="primary" disabled={busy || !preview?.ok}
          onClick={() => run(async () => {
            const done = await applyImport(csv);
            edit("");
            onApplied(`Imported: ${done.created} added, ${done.updated} updated.`);
          })}>Apply import</Button>
      </div>
      {error != null && <ErrorNotice error={error} />}
      {preview && (
        <div className="space-y-2" data-testid="import-preview">
          <Notice tone={preview.ok ? "success" : "danger"}>
            {preview.ok ? `${preview.rows.length} rows are ready to import.` : `${preview.error_count} with errors. Fix the file and preview again.`}
            {preview.file_errors.map((e) => <span key={e} className="block">{e}</span>)}
          </Notice>
          {preview.rows.length > 0 && (
            <Table className="min-w-[36rem]">
              <thead><tr><Th>Line</Th><Th>Email</Th><Th>Title</Th><Th>Change</Th><Th>Problems</Th></tr></thead>
              <tbody>
                {preview.rows.map((r) => (
                  <tr key={r.line}>
                    <Td>{r.line}</Td><Td>{r.email}</Td><Td>{r.title}</Td>
                    <Td><Badge tone={r.action === "create" ? "success" : "info"}>{r.action === "create" ? "New" : "Update"}</Badge></Td>
                    <Td>
                      {r.errors.map((e) => <p key={e} className="text-danger">{e}</p>)}
                      {r.warnings.map((e) => <p key={e} className="text-ink-muted">{e}</p>)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      )}
    </div>
  );
}

function Gap({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-surface px-4 py-3">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-ink">{title} <Badge tone={count ? "danger" : "success"}>{count}</Badge></h3>
      {count > 0 && <ul className="mt-2 space-y-1 text-sm text-ink-muted">{children}</ul>}
    </section>
  );
}

export function HealthPanel() {
  const { data: h, error } = useLoad(getHealth, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!h) return <ListSkeleton rows={4} label="Loading org health" />;
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <Gap title="People with no department" count={h.people_without_department.length}>
        {h.people_without_department.map((p) => <li key={p.user_id}>{p.name}{p.title ? `, ${p.title}` : ""}</li>)}
      </Gap>
      <Gap title="Lines with no owner" count={h.lines_without_owner.length}>
        {h.lines_without_owner.map((l) => <li key={l.id}>{l.name}</li>)}
      </Gap>
      <Gap title="Machines with no owner" count={h.machines_without_owner.length}>
        {h.machines_without_owner.map((m) => <li key={m.id}>{m.name}</li>)}
      </Gap>
      <Gap title={`Managers with over ${h.max_direct_reports} direct reports`} count={h.wide_spans.length}>
        {h.wide_spans.map((m) => <li key={m.user_id}>{m.name}: {m.direct_reports}</li>)}
      </Gap>
      <Gap title="Vacant positions" count={h.vacant_positions.length}>
        {h.vacant_positions.map((p) => <li key={p.position_id}>{p.title}</li>)}
      </Gap>
    </div>
  );
}

export function DepartmentsPanel({ view, onSaved }: { view: OrgView; onSaved: (message: string) => void }) {
  const [names, setNames] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  async function save(key: string, plant_id: string | null, input: { name?: string; hidden?: boolean }) {
    setError(null);
    try { await setDepartment(key, { ...input, plant_id }); onSaved("Department saved."); } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-2">
      <p className="text-sm text-ink-muted">The eight departments. Rename them or hide the ones you do not use; no others can be added.</p>
      {error != null && <ErrorNotice error={error} />}
      <ul className="space-y-2">
        {view.departments.map((d) => {
          const value = names[d.id] ?? d.name;
          return (
            <li key={d.id} className="flex flex-wrap items-center gap-2">
              <Input aria-label={`Name of ${d.name}`} value={value} maxLength={80} readOnly={!view.me.can_edit} className="!w-72 max-w-full"
                onChange={(e) => setNames({ ...names, [d.id]: e.target.value })} />
              {d.hidden && <Badge>Hidden</Badge>}
              {view.me.can_edit && <>
                <Button disabled={!value.trim() || value === d.name} onClick={() => save(d.key, d.plant_id, { name: value.trim() })}>Rename</Button>
                <Button variant="ghost" aria-label={`${d.hidden ? "Show" : "Hide"} ${d.name}`}
                  onClick={() => save(d.key, d.plant_id, { hidden: !d.hidden })}>{d.hidden ? "Show" : "Hide"}</Button>
              </>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
