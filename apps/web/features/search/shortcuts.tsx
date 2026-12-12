"use client";
/**
 * Keyboard shortcuts (brief 175): "?" opens the sheet; "g h" home, "g l" my line, "g w" my work, "/" searches the
 * list on the page (or the sidebar's Go to… when the page has no list search). Ctrl K is handled by the shell.
 * None of them fire while typing in a field or with a modifier held. The key decoding is pure (`shortcutFor`).
 */
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { SHORTCUTS, shortcutFor } from "./shortcut-keys";

const typing = (el: Element | null) => {
  const e = el as HTMLElement | null;
  if (!e?.tagName) return false;
  const tag = e.tagName.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT" || e.isContentEditable) return true;
  return tag === "INPUT" && !["button", "checkbox", "radio", "submit", "reset", "range", "color", "file"].includes(((e as HTMLInputElement).type || "text").toLowerCase());
};

export function ShortcutsHost({ lineId }: { lineId: string | null }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const g = useRef(0);
  const line = useRef(lineId);
  useEffect(() => { line.current = lineId; }, [lineId]);

  useEffect(() => {
    // Capture phase: a list "/" runs before the sidebar's own "/" handler, which then sees defaultPrevented.
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (typing(document.activeElement)) return;
      if (document.querySelector('[role="dialog"][aria-modal="true"]:not([inert])') && e.key !== "?") return;
      const pending = Date.now() - g.current < 1000;
      if (e.key === "g" && !pending) { g.current = Date.now(); return; }
      g.current = 0;
      const action = shortcutFor(e.key === "/" && e.shiftKey ? "?" : e.key, pending);
      if (!action) return;
      if (action === "help") { e.preventDefault(); setOpen((o) => !o); }
      else if (action === "home") { e.preventDefault(); router.push("/"); }
      else if (action === "work") { e.preventDefault(); router.push("/my-work"); }
      else if (action === "line") { e.preventDefault(); router.push(line.current ? `/lines/${encodeURIComponent(line.current)}` : "/lines"); }
      else {
        const box = document.querySelector<HTMLInputElement>('#main input[type="search"], #main [data-list-search]');
        if (box && box.offsetParent !== null) { e.preventDefault(); box.focus(); }
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [router]);

  if (!open) return null;
  return <ShortcutSheet onClose={() => setOpen(false)} />;
}

function ShortcutSheet({ onClose }: { onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    close.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, [onClose]);
  return (
    <div data-shell-chrome className="fixed inset-0 z-[60]">
      <div aria-hidden className="absolute inset-0 bg-ink/50" onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-label="Keyboard shortcuts"
        className="relative mx-auto mt-[12vh] w-full max-w-md rounded-lg bg-surface p-4 shadow-pop max-md:mt-0 max-md:h-full max-md:rounded-none">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-ink">Keyboard shortcuts</h2>
          <button ref={close} type="button" onClick={onClose} className="h-9 rounded-md border border-line px-3 text-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Close</button>
        </div>
        <dl className="mt-3 divide-y divide-line">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="flex items-start gap-3 py-2">
              <dt className="w-24 shrink-0"><kbd className="rounded border border-line bg-surface-sunken px-1.5 py-0.5 font-sans text-xs text-ink">{s.keys}</kbd></dt>
              <dd className="text-sm text-ink-muted">{s.does}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}
