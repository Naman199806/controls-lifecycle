"use client";
/** Export (brief 215): a one-page PDF (the browser's "Save as PDF" of this page, laid out for A4) and the web-page text
 *  for our site. Only an approved study whose text and numbers still match the approval can be exported. */
import Link from "next/link";
import { EmptyState, Button, Card } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { getEvidenceStudy } from "./api";
import { approvedLine, exportBlocker } from "./logic";
import { StudyView } from "./study-view";

const PRINT = `@media print { body * { visibility: hidden !important; } #case-study-page, #case-study-page * { visibility: visible !important; }
  #case-study-page { position: absolute; left: 0; top: 0; width: 100%; border: 0 !important; box-shadow: none !important; } @page { size: A4; margin: 14mm; } }`;

export function EvidenceExportView({ id }: { id: string }) {
  const view = useLoad(() => getEvidenceStudy(id), [id]);
  if (view.error != null) return <EmptyState title="Case study not found" body="Open it from Settings > Case studies." />;
  if (!view.data) return <ListSkeleton rows={3} label="Loading the case study" />;
  const s = view.data;
  const blocked = exportBlocker(s);
  if (blocked) return (
    <div className="space-y-3"><Notice tone="accent" role="alert">{blocked}</Notice><Link className="text-sm underline" href="/settings/case-studies/evidence">Back to the builder</Link></div>
  );
  return (
    <div className="space-y-3">
      <style>{PRINT}</style>
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <Button variant="primary" onClick={() => window.print()}>Download one-page PDF</Button>
        <Link className="text-sm underline" href="/settings/case-studies/evidence">Back to the builder</Link>
        <span className="text-xs text-ink-muted">In the print dialog choose &ldquo;Save as PDF&rdquo;. The page for our site is the one below.</span>
      </div>
      <Card><div id="case-study-page" className="space-y-2 px-6 py-5"><StudyView study={s} approvedLine={approvedLine(s)} /></div></Card>
      {view.error != null && <ErrorNotice error={view.error} />}
    </div>
  );
}
