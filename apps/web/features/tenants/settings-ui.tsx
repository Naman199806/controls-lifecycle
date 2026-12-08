"use client";
/**
 * Small building blocks for the settings and review screens that components/ui does not have yet.
 * Candidates for "Promote to components/ui" (brief 47 owns that folder).
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, cx, Skeleton } from "@/components/ui/primitives";

/** Modal dialog on the native <dialog>: focus trap, Escape and backdrop come from the browser. */
export function Dialog({ open, title, description, onClose, children, footer }: {
  open: boolean; title: ReactNode; description?: ReactNode; onClose: () => void; children?: ReactNode; footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (!open) {
      if (d.open) d.close();
      return;
    }
    // Most callers unmount the dialog instead of closing it, which skips the browser's own focus
    // return: give focus back to the opener ourselves (brief 112, focus lost after closing). The
    // opener is taken only when the dialog really opens, so a re-run of this effect keeps it.
    if (!d.open) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      d.showModal();
    }
    return () => { if (opener.current?.isConnected) opener.current.focus(); };
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
      className="m-auto w-[calc(100%-2rem)] max-w-lg rounded-lg border border-line bg-surface p-0 text-ink shadow-pop backdrop:bg-ink/40">
      {open && (
        <div className="space-y-4 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-ink">{title}</h2>
            {description && <p className="mt-1 text-sm text-ink-muted">{description}</p>}
          </div>
          {children}
          {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">{footer}</div>}
        </div>
      )}
    </dialog>
  );
}

/** Replaces window.confirm for destructive actions. */
export function ConfirmDialog({ open, title, body, confirmLabel, busy, onConfirm, onClose }: {
  open: boolean; title: ReactNode; body: ReactNode; confirmLabel: string; busy?: boolean; onConfirm: () => void; onClose: () => void;
}) {
  return (
    <Dialog open={open} title={title} description={body} onClose={onClose}
      footer={<>
        <Button onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="danger" onClick={onConfirm} disabled={busy}>{busy ? "Working…" : confirmLabel}</Button>
      </>} />
  );
}

/** A read-only value (key, link, id) with a copy button. */
export function CopyField({ label, value, mono = true }: { label: string; value: string; mono?: boolean }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard unavailable: the value is selectable */ }
  }
  return (
    <div className="flex min-w-0 items-center gap-2">
      <input readOnly value={value} aria-label={label} onFocus={(e) => e.currentTarget.select()}
        className={cx("h-9 min-w-0 flex-1 rounded-md border border-line-strong bg-surface-sunken px-3 text-ink focus:border-accent focus:outline-none", mono ? "font-mono text-xs" : "text-sm")} />
      <Button onClick={copy} aria-label={`Copy ${label}`} className="shrink-0">{copied ? "Copied" : "Copy"}</Button>
    </div>
  );
}

/** Small copy button for a value shown elsewhere in the row. */
export function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button size="sm" variant="ghost" aria-label={label} onClick={async () => {
      try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* unavailable */ }
    }}>{copied ? "Copied" : "Copy link"}</Button>
  );
}

type NoticeTone = "success" | "danger" | "info" | "accent";
const NOTICE: Record<NoticeTone, string> = {
  success: "border-success/30 bg-success-soft text-success",
  danger: "border-danger/30 bg-danger-soft text-danger",
  info: "border-info/30 bg-info-soft text-info",
  accent: "border-accent/40 bg-accent-soft text-accent-strong",
};
/** One-line status or warning message. */
export function Notice({ tone = "info", children, role }: { tone?: NoticeTone; children: ReactNode; role?: "status" | "alert" }) {
  return <div role={role ?? (tone === "danger" ? "alert" : "status")} className={cx("rounded-md border px-3 py-2 text-sm", NOTICE[tone])}>{children}</div>;
}

/** Loading rows for a list: skeletons, not a spinner. */
export function ListSkeleton({ rows = 4, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="space-y-2 rounded-lg border border-line bg-surface px-4 py-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 py-1.5">
          <Skeleton className="h-4 w-1/3" /><Skeleton className="h-4 w-1/5" /><Skeleton className="ml-auto h-4 w-16" />
        </div>
      ))}
      <span className="sr-only">{label}…</span>
    </div>
  );
}
