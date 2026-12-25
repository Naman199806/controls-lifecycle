"use client";
/** An empty floor offers three ways to start (brief 349). */
import { Button, ButtonLink, Card } from "@/components/ui/primitives";
import { TAP } from "./panel";

const draftHref = (lineId: string) => `/lines/${lineId}/draft-layout`;

export function EmptyFloor({ lineId, onImport, onDrag }: { lineId: string; onImport: () => void; onDrag: () => void }) {
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4">
      <Card aria-label="Start your floor" className="pointer-events-auto w-full max-w-sm space-y-2 p-4 shadow-pop">
        <h2 className="text-base font-semibold text-ink">Start your floor</h2>
        <Button variant="primary" className={`w-full ${TAP}`} onClick={onImport}>Upload a floor plan</Button>
        <ButtonLink className={`w-full ${TAP}`} href={draftHref(lineId)}>Let Racklore draft it</ButtonLink>
        <Button className={`w-full ${TAP}`} onClick={onDrag}>Drag machines onto it</Button>
      </Card>
    </div>
  );
}
