"use client";
/** A temporary repair leaves the lists only here: what lasting fix replaced it, or why it is accepted as it is, with a
 *  name and a reason (brief 359). */
import { useState } from "react";
import { Button, Field, Input } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { useT } from "@/lib/i18n/use-locale";
import { useYourName } from "../machine-record/use-your-name";
import { closeRepair } from "./api";

export function CloseRepair({ repairId, onClosed }: { repairId: string; onClosed: () => void }) {
  const { t } = useT();
  const [name, setName] = useYourName();
  const [how, setHow] = useState<"replaced" | "accepted" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save() {
    if (!how) return;
    setBusy(true); setError(null);
    try { await closeRepair(repairId, how, reason.trim(), name.trim()); setHow(null); onClosed(); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <div className="print:hidden">
      <div className="flex flex-wrap gap-2">
        {(["replaced", "accepted"] as const).map((h) => (
          <Button key={h} className="min-h-11" aria-expanded={how === h} onClick={() => setHow(how === h ? null : h)}>{t(`carry.${h}`)}</Button>
        ))}
      </div>
      {how && (
        <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <Field label={t(`carry.${how}_reason`)}><Input className="h-11" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
          <Field label={t("run.name")}><Input className="h-11" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} /></Field>
          <Button type="submit" variant="primary" className="min-h-11" disabled={busy || !reason.trim() || !name.trim()}>{t("carry.close_save")}</Button>
          {error != null && <ErrorNotice error={error} />}
        </form>
      )}
    </div>
  );
}
