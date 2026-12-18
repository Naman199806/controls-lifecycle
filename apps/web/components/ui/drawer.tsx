"use client";
/**
 * Side drawer for editing a record while you look at the list (brief 252). Same Base UI focus trap as Dialog:
 * Escape closes, focus returns to what opened it. Short edits use the centred Dialog instead.
 */
import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import type { ReactNode } from "react";
import { useLeaveGuard, useReturnFocus } from "./dialog";
import { Button, cx } from "./primitives";

const PANEL = "fixed inset-y-0 right-0 z-50 flex w-full max-w-md flex-col overflow-y-auto border-l border-line bg-surface p-5 shadow-pop outline-none";

export function Drawer({ open, onOpenChange, title, description, children, className, dirty }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children?: ReactNode;
  className?: string; dirty?: boolean;
}) {
  const finalFocus = useReturnFocus(open);
  const guard = useLeaveGuard(dirty, onOpenChange);
  return (
    <>
      {guard.leaveDialog}
      <BaseDialog.Root open={open} onOpenChange={guard.onOpenChange}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className="fixed inset-0 z-40 bg-ink/20" />
        <BaseDialog.Popup finalFocus={finalFocus} className={cx(PANEL, className)}>
          <BaseDialog.Title className="pr-10 text-base font-semibold text-ink">{title}</BaseDialog.Title>
          {description && <BaseDialog.Description className="mt-1 text-sm text-ink-muted">{description}</BaseDialog.Description>}
          <div className="mt-4 flex-1">{children}</div>
          <BaseDialog.Close render={<Button variant="ghost" size="sm" className="absolute right-3 top-3 min-h-11 min-w-11 md:min-h-0 md:min-w-0" aria-label="Close" />}>✕</BaseDialog.Close>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
      </BaseDialog.Root>
    </>
  );
}
