"use client";
import { Button } from "@/components/ui/primitives";

export function DraftNotice({ text, onRestore, onDiscard }: { text: string | null; onRestore: () => void; onDiscard: () => void }) {
  if (!text) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm">
      <span className="mr-auto">{text}</span>
      <Button size="sm" variant="primary" type="button" onClick={onRestore}>Restore</Button>
      <Button size="sm" type="button" onClick={onDiscard}>Discard</Button>
    </div>
  );
}
