"use client";
import { useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Field, Input } from "@/components/ui/primitives";

/** One-line create form: a name input, optional extra fields, and a submit button. */
export function NameForm({ label, placeholder, onSubmit, children }: {
  label: string; placeholder: string; onSubmit: (name: string) => Promise<void>; children?: ReactNode;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy(true); setError(null);
        try { await onSubmit(name.trim()); setName(""); } catch (err) { setError(err); } finally { setBusy(false); }
      }}
    >
      <div className="min-w-48 flex-1">
        <Field label="Name">
          <Input className="h-10" value={name} onChange={(e) => setName(e.target.value)} placeholder={placeholder} required />
        </Field>
      </div>
      {children}
      <Button type="submit" variant="primary" className="h-10" disabled={busy || !name.trim()}>{busy ? "Saving…" : label}</Button>
      {error != null && <ErrorNotice error={error} className="w-full" />}
    </form>
  );
}
