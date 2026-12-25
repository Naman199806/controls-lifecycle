"use client";
/** The bar above the drawing (undo, redo, 3D, More, Publish) and the one under it (zoom, floor size, floor plan). */
import type { ReactNode } from "react";
import { Button, ButtonLink } from "@/components/ui/primitives";
import { TAP } from "./panel";

/** Brief 353 puts the draft itself beside the floor; until then this is the line's 3D view, which shows what is published. */
export function ThreeDLink({ lineId, unpublished }: { lineId: string; unpublished: boolean }) {
  return <ButtonLink className={TAP} href={`/lines/${encodeURIComponent(lineId)}/3d`}>{unpublished ? "Published floor in 3D" : "See in 3D"}</ButtonLink>;
}

export function TopBar({ canUndo, canRedo, onUndo, onRedo, status, dirty, saveDisabled, onSave, more, onMore, publishDisabled, onPublish, threeD }: {
  canUndo: boolean; canRedo: boolean; onUndo: () => void; onRedo: () => void;
  status: string; dirty: boolean; saveDisabled: boolean; onSave: () => void;
  more: boolean; onMore: () => void; publishDisabled: boolean; onPublish: () => void; threeD: ReactNode;
}) {
  return (
    <div role="toolbar" aria-label="Layout tools" className="flex flex-wrap items-center gap-2">
      <Button className={TAP} onClick={onUndo} disabled={!canUndo}>Undo</Button>
      <Button className={TAP} onClick={onRedo} disabled={!canRedo}>Redo</Button>
      <span role="status" data-testid="save-status" className="text-sm text-ink-muted">{status}</span>
      {dirty && <Button variant="ghost" className={TAP} disabled={saveDisabled} onClick={onSave}>Save draft</Button>}
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {threeD}
        <Button className={TAP} aria-expanded={more} onClick={onMore}>More</Button>
        <Button className={TAP} variant="primary" disabled={publishDisabled} onClick={onPublish}>Publish</Button>
      </div>
    </div>
  );
}

export function ZoomBar({ onZoom, onFit, children }: { onZoom: (k: number) => void; onFit: () => void; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button className={`min-w-11 ${TAP}`} aria-label="Zoom out" onClick={() => onZoom(1.25)}>−</Button>
      <Button className={TAP} onClick={onFit}>Fit</Button>
      <Button className={`min-w-11 ${TAP}`} aria-label="Zoom in" onClick={() => onZoom(1 / 1.25)}>+</Button>
      {children}
    </div>
  );
}
