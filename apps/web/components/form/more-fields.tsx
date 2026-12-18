"use client";
/**
 * Advanced fields fold under "More" (brief 257) unless one of them is required or already has a value.
 * `open` is that decision: the caller says which fields count. A person's own toggle wins after the first click.
 */
import { useState, type ReactNode } from "react";

export function shouldOpen(fields: { required?: boolean; value?: string | null }[]): boolean {
  return fields.some((f) => f.required || (f.value ?? "").trim() !== "");
}

export function MoreFields({ forceOpen, count, children, className }: { forceOpen: boolean; count?: number; children: ReactNode; className?: string }) {
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = chosen ?? forceOpen;
  return (
    <div className={className}>
      <button type="button" aria-expanded={open} aria-controls="more-fields" onClick={() => setChosen(!open)}
        className="inline-flex min-h-10 items-center gap-1 text-sm font-medium text-accent-strong underline focus-visible:outline-2 focus-visible:outline-focus">
        {open ? "Fewer fields" : "More"}{!open && count ? ` (${count})` : ""}
      </button>
      <div id="more-fields" hidden={!open} className="mt-2">{children}</div>
    </div>
  );
}
