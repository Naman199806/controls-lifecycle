"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { addFaultByHand, addPartByHand } from "./scan-api";
import { PagePicture } from "./pictures";
import type { Manual } from "./types";

type Kind = "part" | "fault";
const EMPTY = { part_number: "", manufacturer: "", description: "", quantity: "", code: "", meaning: "", cause: "", remedy: "" };

/** Type a part or a fault code from a page of a manual: pick the page, type, save. The page is its source. */
export function HandEntry({ machineId, manual, onSaved, onClose }:
  { machineId: string; manual: Manual; onSaved: () => void; onClose: () => void }) {
  const [kind, setKind] = useState<Kind>("part");
  const [pageText, setPageText] = useState("1");
  const [v, setV] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);
  const page = Number(pageText);
  const validPage = Number.isInteger(page) && page >= 1 && (!manual.page_count || page <= manual.page_count);
  const ready = validPage && (kind === "part"
    ? v.part_number.trim() && v.manufacturer.trim()
    : v.code.trim() && (v.meaning.trim() || v.cause.trim() || v.remedy.trim()));

  // Focus moves into the panel, and back to the button that opened it when the panel closes.
  useEffect(() => {
    const opener = document.activeElement;
    closeBtn.current?.focus();
    return () => { if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const input = (name: keyof typeof EMPTY, label: string, max: number) => (
    <Field label={label}>
      <Input value={v[name]} maxLength={max} onChange={(e) => setV({ ...v, [name]: e.target.value })} />
    </Field>
  );

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!ready) return;
    setBusy(true); setError(null); setSaved(null);
    const t = (s: string) => s.trim() || undefined;
    try {
      if (kind === "part") {
        await addPartByHand(machineId, manual.document_id, { page, part_number: v.part_number.trim(), manufacturer: v.manufacturer.trim(),
          description: t(v.description), quantity: Number(v.quantity) >= 1 ? Math.floor(Number(v.quantity)) : undefined });
        setSaved(`${v.part_number.trim()} added to the spare-parts list, from page ${page}.`);
      } else {
        await addFaultByHand(machineId, manual.document_id, { page, code: v.code.trim(), meaning: t(v.meaning), cause: t(v.cause), remedy: t(v.remedy) });
        setSaved(`Fault code ${v.code.trim()} saved, from page ${page}.`);
      }
      setV(EMPTY);
      onSaved();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <div role="dialog" aria-modal="false" aria-labelledby="hand-h"
      className="fixed inset-x-0 bottom-0 z-40 max-h-screen overflow-auto border-t border-line bg-surface shadow-pop md:inset-y-0 md:left-auto md:right-0 md:max-h-none md:w-96 md:border-l md:border-t-0">
      <Card className="rounded-none border-0 shadow-none">
        <CardHeader title={<span id="hand-h">Add by hand</span>} subtitle={manual.filename ?? "Manual"}
          actions={<Button ref={closeBtn} variant="secondary" onClick={onClose}>Close</Button>} />
        <form className="space-y-3 px-4 py-3" onSubmit={save}>
          <div className="flex gap-2" role="group" aria-label="What to add">
            <Button type="button" variant={kind === "part" ? "primary" : "secondary"} aria-pressed={kind === "part"} onClick={() => setKind("part")}>Spare part</Button>
            <Button type="button" variant={kind === "fault" ? "primary" : "secondary"} aria-pressed={kind === "fault"} onClick={() => setKind("fault")}>Fault code</Button>
          </div>
          <Field label={manual.page_count ? `Page (1 to ${manual.page_count})` : "Page"}>
            <Input type="number" min={1} max={manual.page_count ?? undefined} value={pageText} onChange={(e) => setPageText(e.target.value)} />
          </Field>
          {validPage && <PagePicture machineId={machineId} documentId={manual.document_id} page={page} />}
          {kind === "part" ? (
            <>
              {input("part_number", "Part number", 80)}
              {input("manufacturer", "Manufacturer", 120)}
              {input("description", "Description (optional)", 300)}
              {input("quantity", "Quantity (optional)", 6)}
            </>
          ) : (
            <>
              {input("code", "Fault code", 12)}
              {input("meaning", "Meaning", 1000)}
              {input("cause", "Cause (optional)", 1000)}
              {input("remedy", "Remedy (optional)", 2000)}
            </>
          )}
          {error != null && <ErrorNotice error={error} />}
          {saved && <p role="status" className="text-sm text-success">{saved}</p>}
          <Button type="submit" variant="primary" className="h-10" disabled={busy || !ready}>Save</Button>
        </form>
      </Card>
    </div>
  );
}
