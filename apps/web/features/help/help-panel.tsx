"use client";
/**
 * Brief 191: the help side panel. A "?" button in every page header (and the "?" key) opens it; Esc closes it and
 * focus goes back to where it was. It is a modal dialog with its own heading, so a screen reader announces it, and
 * the steps are an ordered list. "Still stuck?" is a plain mailto link: nothing is sent from the app.
 */
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Explain } from "@/components/ui/explain";
import { helpFor, supportMailto } from "./pages";

const typing = (el: Element | null) => {
  const e = el as HTMLElement | null;
  if (!e?.tagName) return false;
  const tag = e.tagName.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT" || e.isContentEditable) return true;
  return tag === "INPUT" && !["button", "checkbox", "radio", "submit", "reset", "range", "color", "file"].includes(((e as HTMLInputElement).type || "text").toLowerCase());
};

export function HelpButton() {
  const pathname = usePathname();
  const help = helpFor(pathname);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const has = !!help;

  useEffect(() => { // Opened from Ctrl K ("Help: ...") with ?help=1.
    if (!has) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("help") === "1") {
      url.searchParams.delete("help");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      queueMicrotask(() => setOpen(true));
    }
  }, [has, pathname]);

  useEffect(() => { // "?" opens the panel; on window in capture so the shortcut sheet does not also open.
    if (!has) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || typing(document.activeElement)) return;
      if (document.querySelector('[role="dialog"][aria-modal="true"]:not([inert])') && !document.querySelector("[data-help-panel]")) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      setOpen((o) => !o);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [has]);

  const close = useCallback(() => { setOpen(false); button.current?.focus(); }, []);
  if (!help) return null;
  return (
    <>
      <button ref={button} type="button" data-testid="help-button" aria-label="Help for this page" aria-haspopup="dialog" aria-expanded={open}
        onClick={() => setOpen(true)}
        className="inline-flex size-11 md:size-9 items-center justify-center rounded-full border border-line text-sm font-semibold text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        <span aria-hidden>?</span>
      </button>
      {open && <HelpPanel path={pathname ?? "/"} onClose={close} />}
    </>
  );
}

function HelpPanel({ path, onClose }: { path: string; onClose: () => void }) {
  const help = helpFor(path)!;
  const box = useRef<HTMLDivElement>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => { closeBtn.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
      if (e.key !== "Tab" || !box.current) return;
      const f = [...box.current.querySelectorAll<HTMLElement>("a[href], button:not([disabled])")];
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div data-shell-chrome data-help-panel className="fixed inset-0 z-[60]">
      <div aria-hidden className="absolute inset-0 bg-ink/40" onClick={onClose} />
      <div ref={box} role="dialog" aria-modal="true" aria-labelledby="help-title" data-testid="help-panel"
        className="absolute right-0 top-0 h-full w-full max-w-sm overflow-y-auto bg-surface p-5 shadow-pop">
        <div className="flex items-start justify-between gap-3">
          <h2 id="help-title" className="text-base font-semibold text-ink">Help: {help.title}</h2>
          <button ref={closeBtn} type="button" onClick={onClose}
            className="h-9 rounded-md border border-line px-3 text-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Close</button>
        </div>
        <section className="mt-4" aria-labelledby="help-purpose">
          <h3 id="help-purpose" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">What this page is for</h3>
          <p data-testid="help-purpose" className="mt-1 text-sm text-ink">{help.purpose}</p>
        </section>
        {help.steps && (
          <section className="mt-4" aria-labelledby="help-steps">
            <h3 id="help-steps" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">How to do the main thing</h3>
            <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm text-ink">
              {help.steps.map((s) => <li key={s} data-testid="help-step">{s}</li>)}
            </ol>
          </section>
        )}
        {!!help.terms?.length && (
          <section className="mt-4" aria-labelledby="help-terms">
            <h3 id="help-terms" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Words used here</h3>
            <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink">
              {help.terms.map((t) => <li key={t}><Explain term={t} /></li>)}
            </ul>
          </section>
        )}
        <section className="mt-6 border-t border-line pt-4" aria-labelledby="help-more">
          <h3 id="help-more" className="text-sm font-semibold text-ink">Still stuck?</h3>
          <a data-testid="help-ask" href={supportMailto(help.title, path)}
            className="mt-2 inline-flex h-9 items-center rounded-md bg-accent px-3 text-sm font-medium text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2">
            Ask Racklore
          </a>
          <p className="mt-2 text-xs text-ink-muted">Opens your mail with the page filled in. Nothing is sent until you send it.</p>
        </section>
      </div>
    </div>
  );
}
