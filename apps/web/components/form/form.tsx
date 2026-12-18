"use client";
/** Form shell, error summary, save bar and the unsaved-changes guard (brief 252). */
import { useEffect, useRef, useState, type FormEventHandler, type ReactNode, type RefObject } from "react";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Button, cx } from "@/components/ui/primitives";
import { LEAVE_MESSAGE, type SummaryItem } from "./logic";

export function ErrorSummary({ items, innerRef }: { items: SummaryItem[]; innerRef?: RefObject<HTMLDivElement | null> }) {
  if (!items.length) return null;
  return (
    <div ref={innerRef} tabIndex={-1} role="alert" aria-labelledby="form-errors-title"
      className="rounded-md border border-danger bg-surface p-3 text-sm outline-none">
      <p id="form-errors-title" className="font-semibold text-danger">Fix {items.length === 1 ? "this" : `these ${items.length}`} before saving</p>
      <ul className="mt-1 list-disc pl-5">
        {items.map((i) => (
          <li key={i.key}><a href={i.href} className="text-accent underline"
            onClick={(e) => { e.preventDefault(); const el = document.getElementById(i.href.slice(1)); el?.focus(); el?.scrollIntoView({ block: "center" }); }}>{i.message}</a></li>
        ))}
      </ul>
    </div>
  );
}

export function Form({ onSubmit, summary, summaryRef, children, label, className }: {
  onSubmit: FormEventHandler<HTMLFormElement>; summary?: SummaryItem[]; summaryRef?: RefObject<HTMLDivElement | null>;
  children: ReactNode; label: string; className?: string;
}) {
  return (
    <form noValidate onSubmit={onSubmit} aria-label={label} className={cx("space-y-3", className)}>
      <ErrorSummary items={summary ?? []} innerRef={summaryRef} />
      {children}
    </form>
  );
}

export function SaveBar({ busy, dirty, label = "Save", onCancel, children }: {
  busy?: boolean; dirty?: boolean; label?: string; onCancel?: () => void; children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
      {dirty && <span className="mr-auto text-xs text-ink-muted" role="status">Unsaved changes</span>}
      {children}
      {onCancel && <Button type="button" onClick={onCancel} disabled={busy}>Cancel</Button>}
      <Button type="submit" variant="primary" disabled={busy}>{busy ? "Saving…" : label}</Button>
    </div>
  );
}

/** Warns on tab close/reload while dirty, and on in-page link navigation (asked in the dialog kit, not window.confirm). */
export function UnsavedGuard({ dirty }: { dirty: boolean }) {
  const [pending, setPending] = useState<HTMLAnchorElement | null>(null);
  const bypass = useRef(false);
  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    const click = (e: MouseEvent) => {
      if (bypass.current) { bypass.current = false; return; }
      const a = (e.target as HTMLElement | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || a.getAttribute("href")?.startsWith("#") || e.defaultPrevented) return;
      e.preventDefault(); e.stopPropagation();
      setPending(a);
    };
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("click", click, true);
    return () => { window.removeEventListener("beforeunload", beforeUnload); document.removeEventListener("click", click, true); };
  }, [dirty]);
  return (
    <ConfirmDialog open={pending != null} onOpenChange={(o) => { if (!o) setPending(null); }} title="Leave without saving?" description={LEAVE_MESSAGE}
      confirmLabel="Leave without saving" cancelLabel="Keep editing" danger
      onConfirm={() => { const a = pending; setPending(null); if (a) { bypass.current = true; a.click(); } }} />
  );
}

/** "Saved" said in words, for a screen reader and a quick glance. Render it after a successful save. */
export function SavedNotice({ show, what = "Settings" }: { show: boolean; what?: string }) {
  if (!show) return null;
  return <p role="status" data-testid="saved-notice" className="rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-success">{what} saved.</p>;
}
