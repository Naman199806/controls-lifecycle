"use client";
/** The machine card popover (brief 309), for the line map in 2D and 3D (briefs 310 and 312). Opens on hover (desktop)
 *  and on click or tap; reachable by keyboard (Enter on the trigger, Escape closes). It sits beside the machine and
 *  shrinks to the space left, so it never covers it; at 390 px it goes above or below.
 *
 *  A button trigger:   <MachineCard machineId={id} name={name}>Quick look</MachineCard>
 *  Cover a bigger box: pass `anchor` (an element, a ref, or a virtual element such as a point projected from 3D). */
import { Popover } from "@base-ui/react/popover";
import type { ComponentProps, ReactNode } from "react";
import { MachineCardBody } from "./card-body";

type Positioner = ComponentProps<typeof Popover.Positioner>;

export function MachineCard({ machineId, name, children, className, anchor, side = "right", open, onOpenChange }: {
  machineId: string;
  name: string;
  children: ReactNode;
  className?: string;
  anchor?: Positioner["anchor"];
  side?: Positioner["side"];
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Popover.Trigger openOnHover delay={200} closeDelay={150} aria-label={`Machine card: ${name}`} className={className}>
        {children}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner anchor={anchor} side={side} align="start" sideOffset={8} collisionPadding={8}
          collisionAvoidance={{ side: "flip", align: "shift", fallbackAxisSide: "end" }} className="z-50">
          <Popover.Popup aria-label={`${name}: machine card`} data-machine-card={machineId}
            className="w-88 overflow-y-auto overscroll-contain rounded-lg border border-line bg-surface p-3 text-left shadow-pop outline-none"
            style={{ maxWidth: "var(--available-width)", maxHeight: "var(--available-height)" }}>
            <MachineCardBody machineId={machineId} name={name} />
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
