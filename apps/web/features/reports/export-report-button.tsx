"use client";
import { useState } from "react";
import { Button, ButtonLink } from "@/components/ui/primitives";
import { PlainError } from "@/features/signin/plain-error";
import { useUploadT } from "@/lib/i18n/upload";
import { downloadReport, REPORTS_USE_API } from "./api";
import { paperFor, reportPagePath } from "./report-url";
import type { ReportFormat, ReportScope } from "./types";

/**
 * Risk report export for a plant or machine page. With the API: Download Excel / Download PDF.
 * In mock mode there is no file service, so it opens the print-friendly report page instead.
 * Read only: it downloads a report, it never writes to a plant system.
 */
export function ExportReportButton({ scope, id, plantId, printLink = true }:
  { scope: ReportScope; id: string; plantId?: string; printLink?: boolean }) {
  const { t } = useUploadT();
  const [busy, setBusy] = useState<ReportFormat | null>(null);
  const [error, setError] = useState<unknown>(null);

  if (!REPORTS_USE_API) {
    return <ButtonLink href={reportPagePath(scope, id)} className="h-10">{t("export.open")}</ButtonLink>;
  }

  async function run(format: ReportFormat) {
    setBusy(format); setError(null);
    try {
      await downloadReport(scope, id, format, { plantId, paper: paperFor(typeof navigator !== "undefined" ? navigator.language : undefined) });
    } catch (e) { setError(e); } finally { setBusy(null); }
  }

  return (
    <div className="flex flex-col items-stretch gap-2 sm:items-end">
      <div className="flex flex-wrap gap-2" role="group" aria-label={t("export.group")}>
        <Button className="h-10" disabled={busy != null} onClick={() => void run("xlsx")}>
          {t(busy === "xlsx" ? "export.excel_busy" : "export.excel")}
        </Button>
        <Button className="h-10" disabled={busy != null} onClick={() => void run("pdf")}>
          {t(busy === "pdf" ? "export.pdf_busy" : "export.pdf")}
        </Button>
        {printLink && <ButtonLink href={reportPagePath(scope, id)} variant="ghost" className="h-10">{t("export.print")}</ButtonLink>}
      </div>
      {error != null && <PlainError error={error} />}
    </div>
  );
}
