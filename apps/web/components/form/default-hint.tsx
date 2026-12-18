"use client";
/** The quiet "from: this machine" under a prefilled field, with a one-click clear (brief 257). */
export function FromHint({ text, onClear, field }: { text: string | null | undefined; onClear: () => void; field: string }) {
  if (!text) return null;
  return (
    <span data-testid={`from-${field}`} className="mt-1 flex items-center gap-2 text-xs text-ink-faint">
      <span id={`from-${field}-text`}>{text}</span>
      <button type="button" onClick={onClear} aria-describedby={`from-${field}-text`}
        className="rounded px-1 text-ink-muted underline hover:text-ink focus-visible:outline-2 focus-visible:outline-focus">Clear</button>
    </span>
  );
}
