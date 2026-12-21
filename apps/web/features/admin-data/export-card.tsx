"use client";
/** Export everything (brief 303). */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Skeleton } from "@/components/ui/primitives";
import { fmtTime } from "@/features/compliance/logic";
import { useLoad } from "@/features/plants/use-load";
import { apiBase, canDownload, listExports, requestExport } from "./api";
import { absoluteLink, exportState, fmtBytes } from "./logic";

export function ExportCard() {
  const { data, error, reload } = useLoad(listExports, []);
  const [busy, setBusy] = useState(false);
  const [reqError, setReqError] = useState<unknown>(null);
  const preparing = !!data?.items.some((e) => e.status === "pending");

  useEffect(() => {                                   // the zip is built after the request: poll until it is ready
    if (!preparing) return;
    const t = setTimeout(reload, 3000);
    return () => clearTimeout(t);
  }, [preparing, data, reload]);

  async function ask() {
    setBusy(true); setReqError(null);
    try { await requestExport(); reload(); } catch (e) { setReqError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Export all company data"
        subtitle="A zip with every table as CSV (readings also as Parquet), your files and photos, and a manifest with row counts and checksums. We email you a link that works for 7 days. Key and token hashes are left out."
        actions={<Button onClick={ask} disabled={busy || preparing}>{busy ? "Requesting…" : preparing ? "Preparing…" : "Request export"}</Button>} />
      <div className="px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? (
          <div className="space-y-2" role="status" aria-label="Loading exports">
            <Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" />
          </div>
        ) : data.items.length === 0 ? (
          <p className="text-sm text-ink-muted">No exports yet. Request one to get a copy of everything your company has stored.</p>
        ) : (
          <ul className="divide-y divide-line">
            {data.items.map((e) => {
              const st = exportState(e);
              return (
                <li key={e.id} className="flex flex-col items-start gap-2 py-2.5">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={st.tone}>{st.label}</Badge>
                      <span className="text-sm text-ink">Requested {fmtTime(e.requested_at)}</span>
                    </div>
                    <div className="mt-0.5 text-xs tabular-nums text-ink-muted">
                      {e.status === "failed" ? e.error : e.status === "pending" ? "Building the zip…" : (
                        <>{fmtBytes(e.size_bytes)} · {e.table_count} tables · {e.file_count} files · downloaded {e.downloads}×
                          {e.expires_at && !e.expired && <> · link expires {fmtTime(e.expires_at)}</>}</>
                      )}
                    </div>
                  </div>
                  {st.label === "Ready" && e.download_url && (
                    canDownload()
                      ? <a href={absoluteLink(e.download_url, apiBase())} rel="noreferrer"
                          className="inline-flex min-h-10 items-center justify-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken md:min-h-9">Download zip</a>
                      : <span className="text-xs text-ink-faint">Sample data: connect the app to download</span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {reqError != null && <ErrorNotice error={reqError} className="mt-3" />}
      </div>
    </Card>
  );
}
