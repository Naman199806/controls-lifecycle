"use client";
/**
 * Brief 343: a photo or a sketch under the drawing, to trace. Click two points whose distance you know, type it, and the
 * picture lies under the drawing at that scale. Nothing is recognised from it.
 */
import { useState, type MouseEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { openEditor, saveDraft } from "../layout-editor/api";
import { drawingFrom, emptyDrawing } from "../layout-editor/logic";
import { savePicture } from "./api";
import { scaleBetween, underPicture } from "./logic";

const MAX_SIDE_PX = 3000;
type Point = [number, number];
interface Picture { blob: Blob; href: string; size: Point }

/** Read in the browser and written again as a plain JPEG: smaller to send, upright, and without the camera's data. */
async function load(file: File): Promise<Picture> {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" });
  const k = Math.min(1, MAX_SIDE_PX / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * k);
  canvas.height = Math.round(image.height * k);
  const paint = canvas.getContext("2d")!;
  paint.fillStyle = "white";                                  // a sketch with a see-through ground stays readable
  paint.fillRect(0, 0, canvas.width, canvas.height);
  paint.drawImage(image, 0, 0, canvas.width, canvas.height);
  // toBlob, not a fetch of the data address: the app's content security policy refuses that.
  const blob = await new Promise<Blob>((ok, no) => canvas.toBlob((b) => (b ? ok(b) : no(new Error("no picture"))), "image/jpeg", 0.85));
  return { blob, href: canvas.toDataURL("image/jpeg", 0.85), size: [canvas.width, canvas.height] };
}

export function PictureUnderlay({ lineId, onDone }: { lineId: string; onDone: () => void }) {
  const [picture, setPicture] = useState<Picture | null>(null);
  const [picks, setPicks] = useState<Point[]>([]);
  const [metres, setMetres] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState("");
  const [error, setError] = useState<unknown>(null);
  const scale = picks.length === 2 ? scaleBetween(picks[0], picks[1], Number(metres) * 1000) : null;

  const choose = async (file: File | undefined) => {
    setPicture(null);
    setPicks([]);
    setRefused("");
    setError(null);
    if (!file) return;
    try { setPicture(await load(file)); } catch { setRefused("That file could not be opened as a picture. Use a JPEG or PNG."); }
  };
  const pick = (e: MouseEvent<SVGSVGElement>) => {
    const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(e.currentTarget.getScreenCTM()!.inverse());
    setPicks((all) => (all.length >= 2 ? [[q.x, q.y]] : [...all, [q.x, q.y]]));
  };
  const put = async () => {
    if (!picture || !scale) return;
    setBusy(true);
    setError(null);
    try {
      const { versions, saved } = await openEditor(lineId);
      const document_id = await savePicture(lineId, picture.blob, picture.href, picture.size);
      const drawing = saved ? drawingFrom(saved.layout) : emptyDrawing();
      const newest = versions[0];
      await saveDraft(lineId, underPicture(drawing, document_id, picture.size, scale), { version: newest?.version ?? 0, revision: newest?.revision ?? 0 });
      onDone();
    } catch (e) { setError(e); setBusy(false); }
  };

  return (
    <Card data-testid="picture-underlay">
      <CardHeader title="Trace a photo or sketch" subtitle="It lies under the drawing as a picture. Nothing is read from it, and it does not make a draft to scale." />
      <div className="space-y-2 p-4 text-sm text-ink">
        <Field label="Photo or sketch (JPEG or PNG)">
          <input type="file" accept="image/jpeg,image/png" className="text-sm text-ink" onChange={(e) => void choose(e.target.files?.[0])} />
        </Field>
        {refused && <p role="alert" className="text-danger">{refused}</p>}
        {error != null && <ErrorNotice error={error} />}
        {picture && (
          <>
            <p role="status">{picks.length < 2 ? `Click the ${picks.length ? "second" : "first"} end of a distance you know.` : "Type how far apart the two points really are."}</p>
            <svg viewBox={`0 0 ${picture.size[0]} ${picture.size[1]}`} role="img" aria-label="The picture to trace" onClick={pick}
              className="block max-h-96 w-full cursor-crosshair rounded-md border border-line bg-surface">
              <image href={picture.href} width={picture.size[0]} height={picture.size[1]} />
              {picks.map(([x, y], n) => <circle key={n} data-pick cx={x} cy={y} r={picture.size[0] / 120} className="fill-danger" />)}
            </svg>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Distance between the two points (metres)">
                <Input type="number" min={0} step="any" value={metres} onChange={(e) => setMetres(e.target.value)} />
              </Field>
              <Button variant="primary" disabled={busy || !scale} onClick={put}>Put it under the drawing</Button>
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
