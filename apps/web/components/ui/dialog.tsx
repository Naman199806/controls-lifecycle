"use client";
/**
 * Dialog, confirm dialog and phone sheet on Base UI (brief 208). New wrappers: feature code adopts them in place of
 * hand-rolled overlays. Base UI handles the focus trap, Escape, outside click, scroll lock and focus return to the
 * trigger. Controlled with `open` / `onOpenChange`.
 */
import { AlertDialog as BaseAlert } from "@base-ui/react/alert-dialog";
import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import type { ReactNode } from "react";
import { Button, cx } from "./primitives";
import { LEAVE_MESSAGE } from "../form/logic";

const BACKDROP = "fixed inset-0 z-40 bg-ink/40";
const PANEL = "fixed left-1/2 top-1/2 z-50 max-h-[85vh] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg border border-line bg-surface p-5 shadow-pop outline-none";
const SHEET = "fixed inset-x-0 bottom-0 z-50 max-h-[85vh] overflow-y-auto rounded-t-xl border border-line bg-surface p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] shadow-pop outline-none";

/** Closing (Escape, outside click, the X) asks first when `dirty`. Saving should clear `dirty` before it closes. */
export function guardedClose(dirty: boolean | undefined, onOpenChange: (open: boolean) => void) {
  return (next: boolean) => {
    if (!next && dirty && !window.confirm(LEAVE_MESSAGE)) return;
    onOpenChange(next);
  };
}

export function Dialog({ open, onOpenChange, title, description, children, className, sheet, dirty }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children?: ReactNode;
  className?: string;
  /** Bottom sheet instead of a centred panel (phones). */
  sheet?: boolean;
  /** Unsaved edits inside: closing asks first. */
  dirty?: boolean;
}) {
  return (
    <BaseDialog.Root open={open} onOpenChange={guardedClose(dirty, onOpenChange)}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className={BACKDROP} />
        <BaseDialog.Popup className={cx(sheet ? SHEET : PANEL, className)}>
          <BaseDialog.Title className="text-base font-semibold text-ink">{title}</BaseDialog.Title>
          {description && <BaseDialog.Description className="mt-1 text-sm text-ink-muted">{description}</BaseDialog.Description>}
          <div className="mt-4">{children}</div>
          <BaseDialog.Close render={<Button variant="ghost" size="sm" className="absolute right-3 top-3 min-h-11 min-w-11 md:min-h-0 md:min-w-0" aria-label="Close" />}>✕</BaseDialog.Close>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}

/** A confirmation: Escape and outside click cancel; nothing happens until the person picks the action. */
export function ConfirmDialog({ open, onOpenChange, title, description, confirmLabel = "Confirm", cancelLabel = "Cancel", danger, onConfirm }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode;
  confirmLabel?: string; cancelLabel?: string; danger?: boolean; onConfirm: () => void;
}) {
  return (
    <BaseAlert.Root open={open} onOpenChange={onOpenChange}>
      <BaseAlert.Portal>
        <BaseAlert.Backdrop className={BACKDROP} />
        <BaseAlert.Popup className={PANEL}>
          <BaseAlert.Title className="text-base font-semibold text-ink">{title}</BaseAlert.Title>
          {description && <BaseAlert.Description className="mt-1 text-sm text-ink-muted">{description}</BaseAlert.Description>}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <BaseAlert.Close render={<Button />}>{cancelLabel}</BaseAlert.Close>
            <BaseAlert.Close render={<Button variant={danger ? "danger" : "primary"} />} onClick={onConfirm}>{confirmLabel}</BaseAlert.Close>
          </div>
        </BaseAlert.Popup>
      </BaseAlert.Portal>
    </BaseAlert.Root>
  );
}
