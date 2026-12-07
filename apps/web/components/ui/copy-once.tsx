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
    <div role="status" className="space-y-2 border border-amber-400 bg-amber-50 p-3">
      <p className="font-medium">{label}</p>
      <div className="flex items-center gap-2">
        <input readOnly value={value} onFocus={(e) => e.currentTarget.select()} aria-label={label} className="min-w-0 flex-1 border border-slate-400 bg-white px-2 py-1 font-mono text-xs" />
        <button type="button" onClick={copy} className="border border-slate-500 bg-white px-2 py-1">{copied ? "Copied" : "Copy"}</button>
      </div>
      <p className="text-xs text-amber-900">{warning}</p>
      <button type="button" onClick={onDone} className="text-xs underline">I saved it, hide it</button>
    </div>
  );
}
