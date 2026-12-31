"use client";
/** Files read before brief 394, on the page where imports are listed. Read only: nothing stored is changed. */
import { useEffect, useState } from "react";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { useReadingT } from "@/lib/i18n/reading";
import { listPast, recheck, type PastImport, type Recheck } from "./before-api";

function Row({ imp }: { imp: PastImport }) {
  const { t, locale } = useReadingT();
  const [busy, setBusy] = useState(false);
  const [got, setGot] = useState<Recheck | null>(null);
  const [failed, setFailed] = useState(false);
  async function compare(file: File | undefined) {
    if (!file) return;
    setBusy(true); setGot(null); setFailed(false);
    try { setGot(await recheck(imp, file)); } catch { setFailed(true); } finally { setBusy(false); }
  }
  return (
    <li data-testid="past-import" className="space-y-1 px-4 py-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 break-all text-ink">{imp.filename}
          <span className="ml-2 text-xs text-ink-muted">{new Date(imp.created_at).toLocaleDateString(locale === "es" ? "es" : "en-US")}</span></span>
        <label className="inline-flex min-h-10 cursor-pointer items-center rounded-md border border-line bg-surface px-3 text-sm text-ink focus-within:outline-2 focus-within:outline-accent">
          {busy ? t("reading.before_checking") : t("reading.before_compare")}
          <input type="file" accept=".csv,.txt,.xlsx" className="sr-only" aria-label={t("reading.before_choose", { file: imp.filename })} disabled={busy}
            onChange={(e) => { void compare(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
      </div>
      {failed && <p role="alert" className="text-danger">{t("reading.before_failed")}</p>}
      {got && (
        <div role="status" className="space-y-1">
          <p className="text-ink">{got.compared === 0 ? t("reading.before_nothing") : got.differing === 0
            ? t("reading.before_same", { compared: got.compared }) : t("reading.before_differs", { differing: got.differing, compared: got.compared })}</p>
          <ul className="space-y-0.5 text-xs text-ink-muted">
            {got.differences.map((d) => <li key={`${d.row}-${d.field}`}>{t("reading.before_row", { row: d.row, field: d.field, stored: d.stored, new: d.new || t("reading.before_refused") })}</li>)}
          </ul>
        </div>
      )}
    </li>
  );
}

export function FilesReadBefore() {
  const { t } = useReadingT();
  const [items, setItems] = useState<PastImport[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const load = (cursor: string | null) => listPast(cursor).then((p) => {
    setItems((cur) => (cursor ? [...(cur ?? []), ...p.items] : p.items));
    setNext(p.next_cursor ?? null);
  }, () => setItems((cur) => cur ?? []));
  useEffect(() => { void load(null); }, []);
  if (items === null) return null;
  return (
    <Card className="mt-4" aria-label={t("reading.before_title")}>
      <CardHeader title={t("reading.before_title")} subtitle={t("reading.before_body")}
        actions={!API_CONFIGURED && <Badge tone="info">{t("reading.before_sample")}</Badge>} />
      {items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{t("reading.before_none")}</p>
        : <ul className="divide-y divide-line">{items.map((i) => <Row key={i.id} imp={i} />)}</ul>}
      {next && <div className="px-4 py-2"><Button onClick={() => void load(next)}>{t("reading.before_more")}</Button></div>}
    </Card>
  );
}
