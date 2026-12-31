"use client";
/**
 * Brief 191: the help side panel. A "?" button in every page header (and the "?" key) opens it; Esc closes it and
 * focus goes back to where it was. It is a modal dialog with its own heading, so a screen reader announces it, and
 * the steps are an ordered list. "Still stuck?" is a plain mailto link: nothing is sent from the app.
 */
import { usePathname, useSearchParams } from "next/navigation";
import { useShellT } from "@/lib/i18n/shell";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAccessView } from "@/features/access";
import { hasHelp } from "./has-help";

const HelpPanel = dynamic(() => import("./help-panel-body"), { ssr: false });

const typing = (el: Element | null) => {
  const e = el as HTMLElement | null;
  if (!e?.tagName) return false;
  const tag = e.tagName.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT" || e.isContentEditable) return true;
  return tag === "INPUT" && !["button", "checkbox", "radio", "submit", "reset", "range", "color", "file"].includes(((e as HTMLInputElement).type || "text").toLowerCase());
};

export function HelpButton() {
  const { t } = useShellT();
  const pathname = usePathname();
  const search = useSearchParams();
  const department = useAccessView()?.department;
  const help = hasHelp(pathname);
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
      <button ref={button} type="button" data-testid="help-button" aria-label={t("shell.help")} aria-haspopup="dialog" aria-expanded={open}
        onClick={() => setOpen(true)}
        className="inline-flex size-11 md:size-9 items-center justify-center rounded-full border border-line text-sm font-semibold text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        <span aria-hidden>?</span>
      </button>
      {open && <HelpPanel path={pathname ?? "/"} department={department} focusTask={focusTask} onClose={close} />}
    </>
  );
}

