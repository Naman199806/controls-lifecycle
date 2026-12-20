"use client";
/**
 * Brief 191: the help side panel. A "?" button in every page header (and the "?" key) opens it; Esc closes it and
 * focus goes back to where it was. It is a modal dialog with its own heading, so a screen reader announces it, and
 * the steps are an ordered list. "Still stuck?" is a plain mailto link: nothing is sent from the app.
 */
import { usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Explain } from "@/components/ui/explain";
import { useAccessView } from "@/features/access";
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
  const search = useSearchParams();
  const department = useAccessView()?.department;
  const help = helpFor(pathname, department);
  const [open, setOpen] = useState(false);
  const [focusTask, setFocusTask] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const has = !!help;

  useEffect(() => { // Opened from Ctrl K ("Help: ...") with ?help=1.
    if (!has) return;
    const url = new URL(window.location.href);
    const asked = search.get("help"); // "1" opens the panel; a task id opens it on that task
    if (asked) {
      url.searchParams.delete("help");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      queueMicrotask(() => { setFocusTask(asked === "1" ? null : asked); setOpen(true); });
    }
  }, [has, pathname, search]);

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
      {open && <HelpPanel path={pathname ?? "/"} department={department} focusTask={focusTask} onClose={close} />}
    </>
  );
}

function HelpPanel({ path, department, focusTask, onClose }: { path: string; department?: string | null; focusTask: string | null; onClose: () => void }) {
  const help = helpFor(path, department)!;
  const box = useRef<HTMLDivElement>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeBtn.current?.focus();
    box.current?.querySelector("[data-help-focus]")?.scrollIntoView({ block: "center" });
  }, []);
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
          <h3 id="help-purpose" className="text-xs font-semibold text-ink-muted">What this page is for</h3>
          <p data-testid="help-purpose" className="mt-1 text-sm text-ink">{help.purpose}</p>
        </section>
        {help.forDepartment && <p data-testid="help-department" className="mt-2 text-xs text-ink-muted">Written for your department.</p>}
        {help.tasks.length > 0 && (
          <section className="mt-4" aria-labelledby="help-tasks">
            <h3 id="help-tasks" className="text-xs font-semibold text-ink-muted">The three things people do most here</h3>
            <div className="mt-2 space-y-3">
              {help.tasks.map((t) => (
                <div key={t.id} data-testid="help-task" data-help-task={t.id} {...(t.id === focusTask ? { "data-help-focus": "" } : {})}
                  className={t.id === focusTask ? "rounded-md border border-accent p-2" : "p-2"}>
                  <h4 className="text-sm font-medium text-ink">{t.title}</h4>
                  <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm text-ink">
                    {t.steps.map((s) => <li key={s} data-testid="help-step">{s}</li>)}
                  </ol>
                </div>
              ))}
            </div>
          </section>
        )}
        {(!!help.numbers?.length || !!help.terms?.length) && (
          <section className="mt-4" aria-labelledby="help-terms">
            <h3 id="help-terms" className="text-xs font-semibold text-ink-muted">What the numbers mean</h3>
            <ul className="mt-1 space-y-1 text-sm text-ink">
              {(help.numbers ?? []).map((n) => <li key={n.name}>{n.term ? <Explain term={n.term} /> : <><span className="font-medium">{n.name}</span>: {n.means}</>}</li>)}
              {(help.terms ?? []).filter((t) => !help.numbers?.some((n) => n.term === t)).map((t) => <li key={t}><Explain term={t} /></li>)}
            </ul>
            <p className="mt-2 text-xs text-ink-muted">On the page, click a number with a dotted underline to see where it comes from.</p>
          </section>
        )}
        {path.startsWith("/settings") && (
          <p className="mt-4 text-sm"><a data-testid="help-guide-link" href="/settings/guide" className="text-accent-strong underline">Setting up a plant? Open the admin guide.</a></p>
        )}
        <section className="mt-6 border-t border-line pt-4" aria-labelledby="help-more">
          <h3 id="help-more" className="text-sm font-semibold text-ink">Still stuck?</h3>
          <a data-testid="help-ask" href={supportMailto(help.title, path)}
            className="mt-2 inline-flex h-9 items-center rounded-md bg-accent px-3 text-sm font-medium text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2">
            Ask Racklore
          </a>
          <p className="mt-2 text-xs text-ink-muted">Opens your mail with the page filled in. Nothing is sent until you send it.</p>
        </section>
      </div>
    </div>
  );
}
