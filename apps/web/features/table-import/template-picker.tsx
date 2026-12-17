"use client";
/** Starter templates (brief 243): pick the system the export came from and its columns are filled in before the first
 *  read. The person still sees the preview and confirms; the confirmed mapping is then saved for the source as usual. */
import { useEffect, useState } from "react";
import { Field, Select } from "@/components/ui/primitives";
import { listTemplates } from "@/features/pilot-ready/api";
import { groupTemplates } from "@/features/pilot-ready/logic";
import type { ImportTemplate } from "@/features/pilot-ready/types";

export function TemplatePicker({ value, onPick }: { value: string; onPick: (t: ImportTemplate | null) => void }) {
  const [all, setAll] = useState<ImportTemplate[]>([]);
  useEffect(() => { let live = true; listTemplates().then((t) => { if (live) setAll(t); }, () => {}); return () => { live = false; }; }, []);
  const g = groupTemplates(all);
  const current = all.find((t) => t.key === value);
  return (
    <Field label="Start from a template" hint={current ? `How to export: ${current.how_to_export}` : "Common exports, so the columns are filled in for you."}>
      <Select value={value} aria-label="Start from a template" onChange={(e) => onPick(all.find((t) => t.key === e.target.value) ?? null)}>
        <option value="">No template: read the columns as they are</option>
        <optgroup label="Maintenance (CMMS)">{g.cmms.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}</optgroup>
        <optgroup label="Downtime (MES and SQL)">{g.mes.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}</optgroup>
      </Select>
    </Field>
  );
}
