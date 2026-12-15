"use client";
/** Term tooltip / "what this means" popover (brief 174, rebuilt on Base UI Popover in brief 208). The term shows a
 *  dotted underline. The explanation opens on keyboard focus, hover or tap, closes on Escape, outside click or when
 *  focus leaves, and is tied to the term with aria-describedby so a screen reader reads it out. Entries come from
 *  lib/glossary.ts. */
import { Popover } from "@base-ui/react/popover";
import { useId, useState, type ReactNode } from "react";
import { GLOSSARY, type GlossaryKey } from "@/lib/glossary";

export function Explain({ term, children }: { term: GlossaryKey; children?: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const e = GLOSSARY[term];
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger openOnHover delay={0} closeDelay={80} data-explain={term}
        aria-describedby={open ? id : undefined}
        onFocus={(ev) => { if (ev.currentTarget.matches(":focus-visible")) setOpen(true); }}
        className="cursor-help underline decoration-dotted underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        {children ?? e.term}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="start" sideOffset={4} collisionPadding={8} className="z-50">
          <Popover.Popup id={id} role="tooltip" data-explain-panel={term} initialFocus={false} finalFocus
            className="block w-72 max-w-[80vw] rounded-lg border border-line bg-surface p-3 text-left text-xs font-normal normal-case tracking-normal text-ink shadow-pop outline-none">
            <span className="block font-semibold">{e.term}</span>
            <span className="mt-1 block">{e.plain}</span>
            <span className="mt-1 block text-ink-muted">How: {e.how}</span>
            <span className="mt-1 block font-mono text-ink-faint">Rule: {e.source}</span>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
