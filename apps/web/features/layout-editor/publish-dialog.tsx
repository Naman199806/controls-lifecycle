"use client";
/**
 * Brief 353: before publishing, what will change in plain words. A person who may not publish sends it to someone who
 * may; that person opens the same list and publishes it or sends it back. Loaded when Publish is first pressed.
 */
import { useEffect, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Field, Input } from "@/components/ui/primitives";
import { useMayChange } from "@/features/write-access/needs";
import type { Area } from "../line-map/areas";
import { getVersion, listVersions, requestReview, sendBack } from "./api";
import { ChangeList } from "./change-list";
import { compare, type Comparison } from "./compare";
import { drawingFrom, emptyDrawing } from "./logic";
import { TAP } from "./panel";
import type { Drawing, Issue, Review } from "./types";
import type { Unit } from "./units";

export const PUBLISH_ACTION = "plant_settings.publish_layout";

export interface ToPublish { version: number; drawing: Drawing; issues: Issue[] }

export default function PublishDialog({ lineId, prepare, review, unit, approved, onPublish, onSent, onClose }: {
  lineId: string;
  /** Saves what is waiting and says what would be published. */
  prepare: () => Promise<ToPublish>;
  /** Set when a person opens what was sent to them. */
  review: Review | null;
  unit: Unit;
  approved: readonly Area[];
  onPublish: (version: number) => void;
  onSent: (review: Review, message: string) => void;
  onClose: () => void;
}) {
  const [got, setGot] = useState<(ToPublish & { changes: Comparison; first: boolean }) | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const { allowed, who } = useMayChange(PUBLISH_ACTION);

  useEffect(() => {
    let alive = true;
    (async () => {
      const next = await prepare();
      const current = (await listVersions(lineId)).find((v) => v.current);
      const before = current ? drawingFrom((await getVersion(lineId, current.version)).layout) : emptyDrawing(next.drawing.width_mm, next.drawing.depth_mm);
      if (alive) setGot({ ...next, first: !current, changes: compare(before, next.drawing, { unit, approved }) });
    })().catch((e) => { if (alive) setError(e); });
    return () => { alive = false; };
    // Read once when opened: the drawing cannot change under an open dialog.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = async (job: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await job(); } catch (e) { setError(e); setBusy(false); }
  };
  const stopped = !!got?.issues.length;

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }} title={review ? `Version ${review.version}, sent to be published` : "Before you publish"}
      description="Publishing changes the map, 3D, areas and flow for everyone on the line.">
      <div className="space-y-4">
        {review && (
          <p className="text-sm text-ink">
            {review.requested_by_name ?? "Someone"} sent this{review.note ? `: “${review.note}”` : "."}
            {got && ` ${got.changes.changed ? "" : "It is the same as what is published."}`}
          </p>
        )}
        {error != null && <ErrorNotice error={error} />}
        {!got && error == null && <p role="status" className="text-sm text-ink-muted">Working out what changes</p>}
        {got && <ChangeList changes={got.changes} first={got.first} />}
        {stopped && (
          <ul className="list-disc rounded-md border border-danger bg-danger-soft py-2 pl-7 pr-3 text-sm text-ink">
            {got!.issues.map((i, n) => <li key={n}>{i.message}</li>)}
          </ul>
        )}
        {got && !allowed && (
          <>
            <p data-testid="may-not-publish" className="text-sm text-ink">You can draw but not publish. {who}</p>
            {!review && <Field label="Note for the person who publishes (optional)">
              <Input className={TAP} value={text} maxLength={300} onChange={(e) => setText(e.target.value)} />
            </Field>}
          </>
        )}
        {got && allowed && review && (
          <Field label="If you send it back, say why">
            <Input className={TAP} value={text} maxLength={300} onChange={(e) => setText(e.target.value)} />
          </Field>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button className={TAP} onClick={onClose}>Cancel</Button>
          {got && allowed && review && (
            <Button className={TAP} disabled={busy || !text.trim()} onClick={() => act(async () => onSent(await sendBack(lineId, review.id, text.trim()), `Version ${review.version} was sent back.`))}>Send back</Button>
          )}
          {got && !allowed && !review && (
            <Button className={TAP} variant="primary" disabled={busy || stopped}
              onClick={() => act(async () => onSent(await requestReview(lineId, got.version, text.trim()), `Version ${got.version} was sent to someone who may publish it.`))}>
              Send to someone who may publish
            </Button>
          )}
          {allowed && (
            <Button className={TAP} variant="primary" disabled={!got || busy || stopped} onClick={() => { setBusy(true); onPublish(got!.version); }}>Publish now</Button>
          )}
        </div>
      </div>
    </Dialog>
  );
}
