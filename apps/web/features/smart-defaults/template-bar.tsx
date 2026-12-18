"use client";
/** Form header: pick a saved template, or save what is filled in as one (brief 257). Per person; sharing to the team is a choice. */
import { useState } from "react";
import { Button, Input, Select } from "@/components/ui/primitives";
import type { Template } from "./logic";

export function TemplateBar({ templates, me, onApply, onSave, onDelete, canSave }: {
  templates: Template[]; me: string; canSave: boolean;
  onApply: (t: Template) => void; onSave: (name: string, shared: boolean) => void; onDelete: (id: string) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [picked, setPicked] = useState("");
  const commit = () => { if (!name.trim()) return; onSave(name, shared); setSaving(false); setName(""); setShared(false); };
  const chosen = templates.find((t) => t.id === picked);
  return (
    <div className="flex flex-wrap items-end gap-2 border-b border-line px-4 py-3">
      {templates.length > 0 && (
        <label className="text-xs font-medium text-ink">Template
          <Select aria-label="Template" value={picked} className="mt-1 min-w-48"
            onChange={(e) => { const t = templates.find((x) => x.id === e.target.value); setPicked(e.target.value); if (t) onApply(t); }}>
            <option value="">Start from a template…</option>
            {templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.by !== me ? " (team)" : ""}</option>)}
          </Select>
        </label>
      )}
      {chosen && chosen.by === me && <Button size="sm" onClick={() => { onDelete(chosen.id); setPicked(""); }}>Delete template</Button>}
      {!saving && <Button size="sm" disabled={!canSave} onClick={() => setSaving(true)}>Save as template</Button>}
      {saving && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-xs font-medium text-ink">Template name
            <Input value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } }} maxLength={60} placeholder="Weekly lube PM" className="mt-1 w-56" autoFocus />
          </label>
          <label className="flex min-h-10 items-center gap-2 text-sm text-ink"><input type="checkbox" className="h-5 w-5" checked={shared} onChange={(e) => setShared(e.target.checked)} /> Share with the team</label>
          <Button size="sm" variant="primary" disabled={!name.trim()} onClick={commit}>Save template</Button>
          <Button size="sm" onClick={() => setSaving(false)}>Cancel</Button>
        </div>
      )}
    </div>
  );
}
