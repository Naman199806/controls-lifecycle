"use client";
/** Small pieces shared by the contribution pages (brief 229). */
import Link from "next/link";
import { Select } from "@/components/ui/primitives";
import { periodOptions } from "./logic";

export const recordHref = (id: string, period: string) => `/people/${encodeURIComponent(id)}?period=${period}`;
export const onePagerHref = (id: string, period: string) => `/people/${encodeURIComponent(id)}/one-pager?period=${period}`;

export function PeriodSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const options = periodOptions(new Date());
  return (
    <label className="flex items-center gap-2 text-sm text-ink print:hidden">Period
      <Select aria-label="Period" value={value} className="w-auto" onChange={(e) => onChange(e.target.value)}>
        {!options.some((o) => o.key === value) && <option value={value}>{value}</option>}
        {options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
      </Select>
    </label>
  );
}

export function Footer({ text }: { text?: string }) {
  return (
    <p data-testid="contribution-footer" className="border-t border-line pt-3 text-xs text-ink-muted">
      {text ?? "Facts from Racklore for discussion. Decisions about people are made by managers and HR, not by this software."}
    </p>
  );
}

export function TurnedOff() {
  return (
    <p className="rounded-lg border border-line bg-surface p-4 text-sm text-ink">
      The contribution record is turned off for this company. An owner or admin can turn it on from{" "}
      <Link href="/team/one-pagers" className="underline">one-pagers</Link>.
    </p>
  );
}
