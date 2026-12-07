"use client";
import { useState } from "react";

/** A secret shown once (invite link, API key) with a copy button and a warning. */
export function CopyOnce({ label, value, warning, onDone }: { label: string; value: string; warning: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch { /* clipboard unavailable: the value is selectable */ }
  }
  return (
    <div role="status" className="space-y-2 rounded-lg border border-accent/50 bg-accent-soft p-3">
      <p className="text-sm font-medium text-ink">{label}</p>
      <div className="flex items-center gap-2">
        <input readOnly value={value} onFocus={(e) => e.currentTarget.select()} aria-label={label}
          className="h-10 min-w-0 flex-1 rounded-md border border-line-strong bg-surface px-2 font-mono text-xs text-ink md:h-9" />
        <button type="button" onClick={copy}
          className="h-10 rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken md:h-9">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <p className="text-xs text-accent-ink">{warning}</p>
      <button type="button" onClick={onDone} className="text-xs text-ink-muted underline hover:text-ink">I saved it, hide it</button>
    </div>
  );
}
