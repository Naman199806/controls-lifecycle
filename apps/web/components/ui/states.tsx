import type { ReactNode } from "react";

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <p role="status" aria-live="polite" className="text-sm text-ink-muted">{label}</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg border border-dashed border-line-strong bg-surface p-4 text-center text-sm text-ink-muted">{children}</p>;
}
