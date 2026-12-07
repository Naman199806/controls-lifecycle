export function Loading({ label = "Loading…" }: { label?: string }) {
  return <p role="status" aria-live="polite" className="text-slate-500">{label}</p>;
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="border border-dashed border-slate-300 bg-white p-4 text-center text-slate-500">{children}</p>;
}
