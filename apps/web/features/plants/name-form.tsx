"use client";
import { useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";

/** One-line create form: a name input, optional extra fields, and a submit button. */
export function NameForm({ label, placeholder, onSubmit, children }: {
  label: string; placeholder: string; onSubmit: (name: string) => Promise<void>; children?: ReactNode;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <form
      className="flex flex-wrap items-end gap-2 border border-slate-300 bg-white p-3"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy(true); setError(null);
        try { await onSubmit(name.trim()); setName(""); } catch (err) { setError(err); } finally { setBusy(false); }
      }}
    >
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600">Name</span>
        <input className="border border-slate-400 px-2 py-1" value={name} onChange={(e) => setName(e.target.value)} placeholder={placeholder} required />
      </label>
      {children}
      <button type="submit" disabled={busy || !name.trim()} className="bg-sky-800 px-3 py-1 text-white disabled:opacity-50">{busy ? "Saving…" : label}</button>
      {error != null && <ErrorNotice error={error} className="w-full" />}
    </form>
  );
}
