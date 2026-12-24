"use client";
import { useEffect, useRef } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Skeleton, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getManualPage } from "./api";
import { PagePicture } from "./pictures";
import { quoteLineIndex } from "./logic";
import type { ManualPart } from "./types";

/** The cited page of the manual as extracted text, with the quoted line marked. Evidence, not a verdict.
 *  A right-side drawer (full width on phones) that leaves the list usable; Escape closes it. */
export function PageViewer({ machineId, part, filename, onClose }:
  { machineId: string; part: ManualPart; filename: string | null; onClose: () => void }) {
  const page = useLoad(() => getManualPage(machineId, part.document_id ?? "", part.page), [machineId, part.document_id, part.page]);
  const hit = page.data ? quoteLineIndex(page.data.lines, part.quote, part.line) : -1;
  const marked = useRef<HTMLLIElement>(null);
  useEffect(() => { marked.current?.scrollIntoView({ block: "nearest" }); }, [hit]);
  const closeBtn = useRef<HTMLButtonElement>(null);
  // Closing the drawer gives focus back to the citation that opened it.
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => { if (opener?.isConnected) opener.focus(); };
  }, []);
  useEffect(() => {
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div role="dialog" aria-modal="false" aria-labelledby="page-viewer-h"
      className="fixed inset-x-0 bottom-0 z-40 max-h-[85vh] overflow-auto border-t border-line bg-surface shadow-pop md:inset-y-0 md:left-auto md:right-0 md:max-h-none md:w-[30rem] md:border-l md:border-t-0">
    <Card className="rounded-none border-0 shadow-none">
      <CardHeader
        title={<span id="page-viewer-h">Page {part.page}{page.data ? <span className="font-normal text-ink-muted"> of {page.data.page_count}</span> : null}</span>}
        subtitle={<>{filename ?? "Manual"} · {part.part_number ? <>evidence for <span className="font-mono">{part.part_number}</span></> : "the page an answer cites"}</>}
        actions={<Button ref={closeBtn} variant="secondary" onClick={onClose} aria-label="Close page">Close</Button>}
      />
      <div className="px-4 py-3">
        {page.data?.scanned ? (
          <>
            <PagePicture machineId={machineId} documentId={part.document_id ?? ""} page={part.page} />
            <p className="mt-2 text-xs text-ink-muted">This page is a picture (a scan). Compare what was read with it.</p>
          </>
        ) : page.error != null ? <ErrorNotice error={page.error} /> : !page.data ? (
          <div className="space-y-2" aria-label="Loading page">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-4 w-full" />)}</div>
        ) : (
          <>
            <ol className="max-h-[60vh] overflow-auto rounded-md border border-line bg-surface-sunken py-1 font-mono text-xs leading-5 text-ink">
              {page.data.lines.map((l, i) => (
                <li key={i} ref={i === hit ? marked : undefined}
                  className={cx("flex gap-3 whitespace-pre px-2", i === hit && "bg-accent-soft font-semibold")}>
                  <span className="w-6 shrink-0 select-none text-right text-ink-faint tabular-nums">{i + 1}</span>
                  <span>{l || " "}</span>
                </li>
              ))}
            </ol>
            <p className="mt-2 text-xs text-ink-muted">
              {hit >= 0 ? <>Line {hit + 1} is the quoted line this row came from.</> : part.quote ? <>The quoted line was not found on this page. Reject the row if it does not match the manual.</> : <>The page as it is in the manual.</>}
            </p>
          </>
        )}
      </div>
    </Card>
    </div>
  );
}
