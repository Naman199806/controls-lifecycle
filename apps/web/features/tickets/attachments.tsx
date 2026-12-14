"use client";
/**
 * Files on a ticket: drop, paste or take a photo on a phone. Images show inline as a thumbnail; PDFs and other files
 * are cards. 25 MB a file. The demo keeps a phone-size copy of a picture in this browser; with the API the original is
 * stored per tenant and never behind a public link. Demo sample files are labelled sample.
 */
import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent } from "react";
import { fileUrl, SERVER_MODE } from "./server-store";
import { Button, cx } from "@/components/ui/primitives";
import { checkFile, isImage, sizeText } from "./logic";
import type { Attachment, Person } from "./types";

const MAX_EDGE = 1280;
const MAX_PREVIEW_CHARS = 700_000; // keeps one picture well inside the browser's storage

function readAsDataUrl(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

/** Resize a picture for phone view (long edge 1280 px, JPEG). Falls back to no preview if the browser cannot decode it. */
async function resized(file: File): Promise<string | null> {
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, MAX_EDGE / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bmp.width * scale));
    canvas.height = Math.max(1, Math.round(bmp.height * scale));
    canvas.getContext("2d")?.drawImage(bmp, 0, 0, canvas.width, canvas.height);
    for (const q of [0.82, 0.6, 0.4]) {
      const url = canvas.toDataURL("image/jpeg", q);
      if (url.length <= MAX_PREVIEW_CHARS) return url;
    }
    return null;
  } catch {
    try { const url = await readAsDataUrl(file); return url.length <= MAX_PREVIEW_CHARS ? url : null; } catch { return null; }
  }
}

export async function toAttachment(file: File, by: Person, at: string): Promise<{ attachment?: Attachment; error?: string }> {
  const ok = checkFile(file);
  if (!ok.ok) return { error: ok.message };
  const mime = file.type || "application/octet-stream";
  const preview = isImage({ mime }) ? await resized(file) : null;
  return { attachment: { id: globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`, name: file.name || "photo.jpg", mime, size: file.size, at, by, preview, sample: false, ...(SERVER_MODE ? { file } : {}) } };
}

/** The buttons and the drop target. `onFiles` gets files from any of: choose, take a photo, drop, paste. */
export function FilePicker({ onFiles, compact = false }: { onFiles: (files: File[]) => void; compact?: boolean }) {
  const pick = useRef<HTMLInputElement>(null);
  const cam = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const take = (list: FileList | null, el: HTMLInputElement | null) => { if (list?.length) onFiles([...list]); if (el) el.value = ""; };
  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); if (e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]); };
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}
      className={cx("flex flex-wrap items-center gap-2 rounded-md border border-dashed px-3 py-2", over ? "border-accent bg-accent-soft" : "border-line-strong")} data-testid="drop-zone">
      <input ref={pick} type="file" multiple className="sr-only" aria-label="Attach files" tabIndex={-1} onChange={(e) => take(e.target.files, pick.current)} />
      <input ref={cam} type="file" accept="image/*" capture="environment" className="sr-only" aria-label="Take a photo" tabIndex={-1} onChange={(e) => take(e.target.files, cam.current)} />
      <Button type="button" className="min-h-11 md:min-h-0" onClick={() => pick.current?.click()}>Attach files</Button>
      <Button type="button" className="min-h-11 md:min-h-0" onClick={() => cam.current?.click()}>Take a photo</Button>
      {!compact && <span className="text-xs text-ink-muted">Drop files here or paste a picture. Up to 25 MB each.</span>}
    </div>
  );
}

/** Files from a paste event (a screenshot or a copied picture). */
export function pastedFiles(e: ClipboardEvent): File[] {
  return [...e.clipboardData.files];
}

/** A file on the server shows through a short-lived link, asked for when it is on screen and never kept. */
function useRemotePreview(a: Attachment): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!a.remote || !isImage(a)) return;
    let live = true;
    fileUrl(a.id, true).then((u) => { if (live) setUrl(u); }, () => {});
    return () => { live = false; };
  }, [a]);
  return url;
}

export function AttachmentView({ a, onRemove }: { a: Attachment; onRemove?: () => void }) {
  const [big, setBig] = useState(false);
  const remote = useRemotePreview(a);
  const shown: Attachment = remote && !a.preview ? { ...a, preview: remote } : a;
  return <AttachmentCard a={shown} onRemove={onRemove} big={big} setBig={setBig} />;
}

function AttachmentCard({ a, onRemove, big, setBig }: { a: Attachment; onRemove?: () => void; big: boolean; setBig: (f: (b: boolean) => boolean) => void }) {
  const open = async () => { try { window.open(await fileUrl(a.id, false), "_blank", "noopener"); } catch { /* the page shows the server's error elsewhere */ } };
  const note = a.sample ? "Sample file" : null;
  if (isImage(a) && a.preview) {
    return (
      <figure data-testid="attachment" className="inline-block max-w-full">
        <button type="button" onClick={() => setBig((b) => !b)} aria-expanded={big} aria-label={`${big ? "Shrink" : "Enlarge"} picture ${a.name}`}
          className="block overflow-hidden rounded-md border border-line focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          {/* eslint-disable-next-line @next/next/no-img-element -- a data: preview kept in the browser */}
          <img src={a.preview} alt={`${a.name}${a.sample ? " (sample)" : ""}`} className={cx("block h-auto object-contain", big ? "max-h-[70vh] w-full max-w-2xl" : "max-h-40 max-w-full sm:max-h-48")} />
        </button>
        <figcaption className="mt-1 text-xs text-ink-muted">{a.name} · {sizeText(a.size)}{note && <> · <span className="font-medium">{note}</span></>}
          {onRemove && <button type="button" onClick={onRemove} className="ml-2 underline" aria-label={`Remove ${a.name}`}>Remove</button>}</figcaption>
      </figure>
    );
  }
  return (
    <div data-testid="attachment" className="flex max-w-sm items-center gap-3 rounded-md border border-line bg-surface px-3 py-2">
      <span aria-hidden className="flex h-10 w-9 shrink-0 items-center justify-center rounded bg-surface-sunken text-xs font-semibold text-ink-muted">{(a.name.split(".").pop() ?? "file").slice(0, 4).toUpperCase()}</span>
      <div className="min-w-0 text-sm">
        <p className="truncate font-medium text-ink" title={a.name}>{a.remote ? <button type="button" onClick={() => void open()} className="underline">{a.name}</button> : a.name}</p>
        <p className="text-xs text-ink-muted">{sizeText(a.size)}{note && <> · <span className="font-medium">{note}</span></>}{!a.sample && !a.preview && !a.remote && " · the demo keeps the name and size only"}</p>
      </div>
      {onRemove && <button type="button" onClick={onRemove} className="ml-auto text-xs underline" aria-label={`Remove ${a.name}`}>Remove</button>}
    </div>
  );
}
