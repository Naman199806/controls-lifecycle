"use client";
/** Show and edit the six kinds of section content (brief 202): rich text, table, checklist, photos, contacts, links. */
import Link from "next/link";
import { DraftNotice, useDraft } from "@/components/form";
import { Button, Input, cx } from "@/components/ui/primitives";
import { RichText } from "@/features/tickets/bits";
import { emptyContent, newId } from "./logic";
import type { Column, Content, ContentKind, Contact, CheckItem, DiffRow, GalleryItem, LinkItem, Row } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const noopId = () => null;
const CTX = { people: [], machines: [] };
const cell = "px-2 py-1.5 text-sm";
const field = "h-9 w-full min-w-[5rem] rounded-md border border-line-strong bg-surface px-2 text-sm text-ink focus:border-accent focus:outline-none";

// ---- read ------------------------------------------------------------------------------------------------------------

export function ContentView({ kind, content }: { kind: ContentKind; content: Content }) {
  if (kind === "rich_text") {
    const t = String(content.text ?? "");
    return t.trim() ? <RichText text={t} ctx={CTX} numberToId={noopId} /> : <Empty />;
  }
  if (kind === "table") {
    const cols = (content.columns ?? []) as Column[]; const rows = (content.rows ?? []) as Row[];
    if (!rows.length) return <Empty />;
    return (
      <div className="overflow-x-auto" tabIndex={0}><NamedTable className="w-full min-w-[28rem] text-left">
        <thead><tr className="border-b border-line text-xs text-ink-muted">{cols.map((c) => <th key={c.key} scope="col" className={cx(cell, "font-medium")}>{c.label}{c.unit && <span className="ml-1 font-normal">({c.unit})</span>}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id} className="border-b border-line last:border-0">{cols.map((c) => <td key={c.key} className={cell}>{r.cells[c.key]}</td>)}</tr>)}</tbody>
      </NamedTable></div>
    );
  }
  if (kind === "checklist") {
    const items = (content.items ?? []) as CheckItem[];
    return items.length ? <ol className="list-decimal space-y-1 pl-5 text-sm text-ink">{items.map((i) => <li key={i.id}>{i.text}</li>)}</ol> : <Empty />;
  }
  if (kind === "gallery") {
    const items = (content.items ?? []) as GalleryItem[];
    return items.length ? (
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{items.map((i) => (
        <li key={i.id} className="rounded-md border border-line p-2 text-sm">
          {i.url ? <a href={i.url} className="mb-2 block text-xs text-accent-strong hover:underline" rel="noreferrer noopener" target="_blank">Open photo</a> : null}
          <p className="font-medium text-ink [overflow-wrap:anywhere]">{i.name}</p>{i.caption && <p className="text-xs text-ink-muted">{i.caption}</p>}
        </li>))}</ul>
    ) : <Empty />;
  }
  if (kind === "contacts") {
    const people = (content.people ?? []) as Contact[];
    return people.length ? (
      <ul className="grid gap-2 sm:grid-cols-2">{people.map((p) => (
        <li key={p.id} className="rounded-md border border-line px-3 py-2 text-sm"><p className="font-medium text-ink">{p.name}{p.shift && <span className="ml-2 text-xs font-normal text-ink-muted">{p.shift}</span>}</p>
          <p className="text-xs text-ink-muted">{[p.role, p.phone, p.email].filter(Boolean).join(" · ")}</p></li>))}</ul>
    ) : <Empty />;
  }
  const links = (content.items ?? []) as LinkItem[];
  return links.length ? (
    <ul className="space-y-1 text-sm">{links.map((l) => (
      <li key={l.id}>{l.url.startsWith("/") ? <Link href={l.url} className="font-medium text-accent-strong hover:underline">{l.label}</Link>
        : <a href={l.url || undefined} className="font-medium text-accent-strong hover:underline" rel="noreferrer noopener" target="_blank">{l.label}</a>}
        {l.kind && <span className="ml-2 text-xs text-ink-muted">{l.kind}</span>}</li>))}</ul>
  ) : <Empty />;
}
const Empty = () => <p className="text-sm text-ink-muted">Nothing here yet.</p>;

// ---- edit ------------------------------------------------------------------------------------------------------------

type Setter = (c: Content) => void;

export function ContentEditor({ kind, value, onChange, label }: { kind: ContentKind; value: Content; onChange: Setter; label: string }) {
  if (kind === "rich_text") return <RichTextEditor label={label} value={value} onChange={onChange} />;
  if (kind === "table") return <TableEditor value={value} onChange={onChange} label={label} />;
  if (kind === "checklist") return <ListEditor label={label} items={(value.items ?? []) as CheckItem[]} fields={[{ k: "text", placeholder: "Step" }]} blank={() => ({ id: newId(), text: "", done: false })} onChange={(items) => onChange({ items })} />;
  if (kind === "gallery") return <ListEditor label={label} items={(value.items ?? []) as GalleryItem[]} fields={[{ k: "name", placeholder: "File name" }, { k: "caption", placeholder: "Caption" }]} blank={() => ({ id: newId(), name: "", url: "", caption: "" })} onChange={(items) => onChange({ items })} />;
  if (kind === "contacts") return <ListEditor label={label} items={(value.people ?? []) as Contact[]} fields={[{ k: "name", placeholder: "Name" }, { k: "role", placeholder: "Role" }, { k: "shift", placeholder: "Shift" }, { k: "phone", placeholder: "Phone" }, { k: "email", placeholder: "Email" }]} blank={() => ({ id: newId(), name: "", role: "", phone: "", email: "", shift: "" })} onChange={(people) => onChange({ people })} />;
  return <ListEditor label={label} items={(value.items ?? []) as LinkItem[]} fields={[{ k: "label", placeholder: "Label" }, { k: "url", placeholder: "/tickets or https://…" }]} blank={() => ({ id: newId(), label: "", kind: "url", ref: "", url: "" })} onChange={(items) => onChange({ items })} />;
}

/** Long text autosaves a local draft, so a closed tab or a lost connection does not lose the edit (brief 252). */
function RichTextEditor({ label, value, onChange }: { label: string; value: Content; onChange: Setter }) {
  const text = String(value.text ?? "");
  const draft = useDraft(`line-book:${label}`, text, (t) => onChange({ text: t }));
  return (
    <div className="space-y-2">
      <DraftNotice text={draft.offerText} onRestore={draft.restore} onDiscard={draft.discard} />
      <textarea aria-label={label} value={text} rows={8} maxLength={20000} onChange={(e) => onChange({ text: e.target.value })}
        className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" />
    </div>
  );
}

function ListEditor<T extends { id: string }>({ label, items, fields, blank, onChange }: {
  label: string; items: T[]; fields: { k: keyof T & string; placeholder: string }[]; blank: () => T; onChange: (items: T[]) => void;
}) {
  const set = (i: number, k: string, v: string) => onChange(items.map((it, n) => (n === i ? { ...it, [k]: v } : it)));
  return (
    <div className="space-y-2" role="group" aria-label={label}>
      {items.map((it, i) => (
        <div key={it.id} className="flex flex-wrap items-center gap-2" data-testid="list-row">
          {fields.map((f) => <input key={f.k} aria-label={`${f.placeholder} ${i + 1}`} placeholder={f.placeholder} value={String(it[f.k] ?? "")} maxLength={300} onChange={(e) => set(i, f.k, e.target.value)} className={cx(field, "flex-1")} />)}
          <Button size="sm" variant="ghost" aria-label={`Remove entry ${i + 1}`} onClick={() => onChange(items.filter((_, n) => n !== i))}>Remove</Button>
        </div>
      ))}
      <Button size="sm" onClick={() => onChange([...items, blank()])}>Add an entry</Button>
    </div>
  );
}

function TableEditor({ value, onChange, label }: { value: Content; onChange: Setter; label: string }) {
  const cols = (value.columns ?? emptyContent("table").columns) as Column[];
  const rows = (value.rows ?? []) as Row[];
  const setCell = (ri: number, key: string, v: string) => onChange({ columns: cols, rows: rows.map((r, n) => (n === ri ? { ...r, cells: { ...r.cells, [key]: v } } : r)) });
  return (
    <div className="space-y-2" role="group" aria-label={label}>
      <div className="overflow-x-auto" tabIndex={0}>
        <NamedTable className="w-full min-w-[28rem] text-left">
          <thead><tr className="text-xs text-ink-muted">{cols.map((c) => <th key={c.key} scope="col" className={cx(cell, "font-medium")}>{c.label}{c.unit && ` (${c.unit})`}</th>)}<th className={cell}><span className="sr-only">Row actions</span></th></tr></thead>
          <tbody>{rows.map((r, ri) => (
            <tr key={r.id} data-testid="table-row">
              {cols.map((c) => <td key={c.key} className="px-1 py-1"><input aria-label={`${c.label}, row ${ri + 1}`} value={r.cells[c.key] ?? ""} maxLength={300} onChange={(e) => setCell(ri, c.key, e.target.value)} className={field} /></td>)}
              <td className="px-1 py-1"><Button size="sm" variant="ghost" aria-label={`Remove row ${ri + 1}`} onClick={() => onChange({ columns: cols, rows: rows.filter((_, n) => n !== ri) })}>Remove</Button></td>
            </tr>))}</tbody>
        </NamedTable>
      </div>
      <Button size="sm" onClick={() => onChange({ columns: cols, rows: [...rows, { id: newId(), cells: Object.fromEntries(cols.map((c) => [c.key, ""])) }] })}>Add a row</Button>
    </div>
  );
}

// ---- diff ------------------------------------------------------------------------------------------------------------

const ROW_STATUS: Record<DiffRow["status"], string> = { same: "", changed: "Changed", added: "Added", removed: "Removed" };

/** The old and new side by side: changed cells highlighted, and a word for every highlight so colour is never the only cue. */
export function DiffTable({ columns, rows }: { columns: Column[]; rows: DiffRow[] }) {
  return (
    <div className="overflow-x-auto" tabIndex={0}>
      <NamedTable className="w-full min-w-[32rem] text-left" aria-label="Changes, old against new" data-testid="diff-table">
        <thead><tr className="border-b border-line text-xs text-ink-muted"><th className={cx(cell, "font-medium")}>Row</th>{columns.map((c) => <th key={c.key} scope="col" className={cx(cell, "font-medium")}>{c.label}</th>)}</tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id} data-status={r.status} className={cx("border-b border-line last:border-0", r.status === "added" && "bg-success-soft", r.status === "removed" && "bg-danger-soft")}>
            <td className={cx(cell, "text-xs text-ink-muted")}>{ROW_STATUS[r.status] || "Same"}</td>
            {columns.map((c) => {
              const x = r.cells[c.key];
              return (
                <td key={c.key} className={cx(cell, x?.changed && r.status === "changed" && "bg-accent-soft font-medium")} data-changed={x?.changed && r.status === "changed" ? "true" : undefined}>
                  {r.status === "changed" && x?.changed ? <><span className="text-ink-muted line-through"><span className="sr-only">Was </span>{x.old}</span> <span aria-hidden>→</span> <span><span className="sr-only">now </span>{x.new}</span></>
                    : r.status === "removed" ? <span className="line-through">{x?.old}</span> : x?.new}
                </td>
              );
            })}
          </tr>))}</tbody>
      </NamedTable>
    </div>
  );
}

export function TextDiff({ lines }: { lines: { op: "same" | "add" | "del"; text: string }[] }) {
  if (!lines.length) return <p className="px-1 text-sm text-ink-muted">No text changes.</p>;
  return (
    <ol aria-label="Text changes" className="overflow-x-auto font-mono text-xs leading-6" data-testid="text-diff">
      {lines.map((d, i) => (
        <li key={i} className={d.op === "add" ? "bg-success-soft text-ink" : d.op === "del" ? "bg-danger-soft text-ink-muted line-through" : "text-ink-muted"}>
          <span aria-hidden className="inline-block w-6 select-none text-center">{d.op === "add" ? "+" : d.op === "del" ? "\u2212" : ""}</span>
          <span className="sr-only">{d.op === "add" ? "Added: " : d.op === "del" ? "Removed: " : ""}</span>
          <span className="whitespace-pre-wrap">{d.text || " "}</span>
        </li>))}
    </ol>
  );
}

export { Input };
