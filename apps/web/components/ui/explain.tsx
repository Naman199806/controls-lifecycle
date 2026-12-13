"use client";
/** Term tooltip / "what this means" popover (brief 174). The term shows a dotted underline. The explanation opens on
 *  keyboard focus, hover or tap, closes on Escape or when focus leaves, and is tied to the term with aria-describedby
 *  so a screen reader reads it out. Entries come from lib/glossary.ts. */
import { useId, useState, type ReactNode } from "react";
import { GLOSSARY, type GlossaryKey } from "@/lib/glossary";

export function Explain({ term, children }: { term: GlossaryKey; children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const e = GLOSSARY[term];
  return (
    <span className="relative inline-block" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}
      onBlur={(ev) => { if (!ev.currentTarget.contains(ev.relatedTarget as Node | null)) setOpen(false); }}
      onKeyDown={(ev) => { if (ev.key === "Escape") setOpen(false); }}>
      <button type="button" data-explain={term} aria-describedby={open ? id : undefined} aria-expanded={open}
        onFocus={() => setOpen(true)} onClick={() => setOpen(true)}
        className="cursor-help underline decoration-dotted underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        {children ?? e.term}
      </button>
      {open && (
        <span id={id} role="tooltip" data-explain-panel={term}
          className="absolute left-0 top-full z-30 mt-1 block w-72 max-w-[80vw] rounded-lg border border-line bg-surface p-3 text-left text-xs font-normal normal-case tracking-normal text-ink shadow-pop">
          <span className="block font-semibold">{e.term}</span>
          <span className="mt-1 block">{e.plain}</span>
          <span className="mt-1 block text-ink-muted">How: {e.how}</span>
          <span className="mt-1 block font-mono text-ink-faint">Rule: {e.source}</span>
        </span>
      )}
    </span>
  );
}
