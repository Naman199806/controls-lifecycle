"use client";
/** Under a number (brief 373): which source it was counted from and where that changes in the period shown. A person
 *  allowed to change the line's settings can choose the export for a stretch, and undo it. */
import { useEffect, useState, type FormEvent } from "react";
import { useMayChange } from "@/features/write-access/needs";
import { useSourceT } from "@/lib/i18n/source";
import { chooseExport, getDataSource, undoChoice, type DataSource } from "./api";
import { changes, headline, SHOWN } from "./logic";

const FIELD = "mt-0.5 block min-h-11 w-full min-w-0 rounded-md border border-line bg-surface px-2 text-sm text-ink md:min-h-9";
const BUTTON = "min-h-11 rounded-md border border-line bg-surface px-3 text-sm font-medium text-ink md:min-h-9";

export default function SourceNote({ lineId, from, to }: { lineId: string; from: string; to: string }) {
  const { t, locale } = useSourceT();
  const may = useMayChange("plant_settings.edit");
  const [data, setData] = useState<DataSource | null>(null);
  const [turn, setTurn] = useState(0);
  const [form, setForm] = useState({ from: "", to: "", name: "", reason: "" });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    // a page may give plain dates
    getDataSource(lineId, new Date(from).toISOString(), new Date(to).toISOString()).then((d) => { if (live) setData(d); }, () => { if (live) setData(null); });
    return () => { live = false; };
  }, [lineId, from, to, turn]);
  const said = data ? headline(data, t) : null;
  if (!data || !said) return null;
  const when = (iso: string) => new Date(iso).toLocaleString(locale === "es" ? "es" : "en-US", { dateStyle: "medium", timeStyle: "short" });
  const listed = changes(data, t, when);
  const change = async (act: () => Promise<void>) => {
    setBusy(true); setFailed(false);
    try { await act(); setTurn((n) => n + 1); } catch { setFailed(true); } finally { setBusy(false); }
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    void change(() => chooseExport(lineId, { from: new Date(form.from).toISOString(), to: new Date(form.to).toISOString(), name: form.name, reason: form.reason }));
  };
  const input = (key: keyof typeof form, type = "text") => (
    <label className="block min-w-0">{t(`source.${key}`)}
      <input className={FIELD} type={type} required value={form[key]} maxLength={key === "reason" ? 500 : 120}
        onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} />
    </label>
  );
  const canChoose = may.allowed && (data.export_present && data.source !== "export" || data.choices.length > 0);
  return (
    <div className="text-xs text-ink-muted" data-data-source={data.source}>
      <p>{said}</p>
      {listed.length > 0 && (
        <details>
          <summary className="min-h-11 cursor-pointer py-3 md:min-h-0 md:py-1">{t("source.changes")}</summary>
          <ul className="list-disc break-words pl-4 tabular-nums">{listed.map((l, i) => <li key={`${i}-${l}`}>{l}</li>)}</ul>
          {data.stretches.length > SHOWN && <p>{t("source.more", { shown: SHOWN, n: data.stretches.length })}</p>}
        </details>
      )}
      {canChoose && (
        <details>
          <summary className="min-h-11 cursor-pointer py-3 md:min-h-0 md:py-1">{t("source.choose")}</summary>
          <form onSubmit={save} className="space-y-2 rounded-md border border-line bg-surface p-3">
            <p>{t("source.choose_note")}</p>
            <div className="grid gap-2 sm:grid-cols-2">{input("from", "datetime-local")}{input("to", "datetime-local")}{input("name")}{input("reason")}</div>
            <button type="submit" className={BUTTON} disabled={busy}>{busy ? t("source.saving") : t("source.save")}</button>
            {failed && <p role="alert" className="text-ink">{t("source.failed")}</p>}
          </form>
          {data.choices.length > 0 && (
            <ul className="mt-2 space-y-2">
              {data.choices.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-2 break-words">
                  <span className={c.undone_at ? "line-through" : "text-ink"}>{t("source.choice", { from: when(c.start), to: when(c.end), reason: c.reason, name: c.name })}</span>
                  {c.undone_at
                    ? <span>{t("source.undone", { name: c.undone_by ?? "" })}</span>
                    : <button type="button" className={BUTTON} disabled={busy || !form.name.trim()} title={form.name.trim() ? undefined : t("source.undo_needs_name")}
                        onClick={() => void change(() => undoChoice(lineId, c.id, form.name))}>{t("source.undo")}</button>}
                </li>
              ))}
            </ul>
          )}
        </details>
      )}
    </div>
  );
}
