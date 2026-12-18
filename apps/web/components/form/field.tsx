"use client";
/** One field: label, hint, inline error (shown after blur), required said in words (brief 252). */
import { cloneElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";

export function FormField({ id, label, hint, error, required, children, className }: {
  id: string; label: ReactNode; hint?: ReactNode; error?: string | null; required?: boolean;
  /** One input, select or textarea. It gets the id, aria-invalid and aria-describedby. */
  children: ReactElement<Record<string, unknown>>; className?: string;
}) {
  const hintId = hint ? `${id}-hint` : undefined;
  const errId = error ? `${id}-error` : undefined;
  const control = isValidElement(children)
    ? cloneElement(children, { id, "aria-invalid": error ? true : undefined, "aria-required": required ? true : undefined,
        "aria-describedby": [hintId, errId].filter(Boolean).join(" ") || undefined })
    : children;
  return (
    <div className={cx("block", className)}>
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-ink">
        {label} <span className="font-normal text-ink-muted">{required ? "(required)" : "(optional)"}</span>
      </label>
      {control}
      {hint && <span id={hintId} className="mt-1 block text-xs text-ink-faint">{hint}</span>}
      {error && <span id={errId} role="alert" className="mt-1 block text-xs font-medium text-danger">{error}</span>}
    </div>
  );
}

export function FieldGroup({ legend, children, className }: { legend: ReactNode; children: ReactNode; className?: string }) {
  return (
    <fieldset className={cx("space-y-3", className)}>
      <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">{legend}</legend>
      {children}
    </fieldset>
  );
}
