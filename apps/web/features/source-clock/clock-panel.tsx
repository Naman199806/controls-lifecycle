"use client";
/** The connect page's part on the source's clock (brief 366): what it reads now, and the correction a person may
 *  accept from a date, end once the clock was set right, or undo. Nothing here sets a clock at the plant. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { Needs } from "@/features/write-access/needs";
import { useConnectT } from "@/lib/i18n/connect";
import { acceptCorrection, endCorrection, undoCorrection } from "./api";
import { dateTime } from "./date";
import { amount, correctedText, isWrong, outgrown, statusText, wrongText } from "./logic";
import type { Clock } from "./types";
import { useClocks } from "./use-clocks";

/** A datetime-local value for a moment, in this device's time. */
function localValue(d: Date): string {
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function Correct({ c, onDone }: { c: Clock; onDone: () => void }) {
  const { t, locale } = useConnectT();
  const measured = c.offset_s ?? 0;
  const later = measured > 0;
  const [minutes, setMinutes] = useState(() => String(Math.round(Math.abs(measured) / 60)));
  const [from, setFrom] = useState(() => localValue(new Date(Date.now() - 24 * 3_600_000)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = async (what: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await what(); onDone(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  if (c.correction) {
    return (
      <div className="space-y-2">
        <p data-testid="clock-correction">{correctedText(c, t, (iso) => dateTime(iso, locale))}</p>
        {outgrown(c) && <p>{t("clock.outgrown", { source: c.label, amount: amount(c.residual_s!, t) })}</p>}
        <Needs action="connections.edit" hide>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => run(() => undoCorrection(c.connection_id))}>{t("clock.undo")}</Button>
            {!c.correction.until_ts && (!isWrong(c) || outgrown(c)) && (
              <Button disabled={busy} onClick={() => run(() => endCorrection(c.connection_id, new Date().toISOString()))}>{t("clock.end")}</Button>
            )}
          </div>
        </Needs>
        {error != null && <ErrorNotice error={error} />}
      </div>
    );
  }
  if (!isWrong(c) || c.verdict === "jumping") return null;           // a clock that keeps changing has no one correction
  return (
    <Needs action="connections.edit" hide>
      <form className="space-y-2" onSubmit={(e) => {
        e.preventDefault();
        const n = Number(minutes);
        const at = new Date(from);
        if (!(n >= 1) || Number.isNaN(at.getTime())) { setError(new Error(t("clock.need"))); return; }
        void run(() => acceptCorrection(c.connection_id, (later ? 1 : -1) * n * 60, at.toISOString()));
      }}>
        <p>{t(later ? "clock.offer_later" : "clock.offer_earlier", { amount: amount(measured, t) })}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t(later ? "clock.add_minutes" : "clock.take_minutes")}>
            <Input type="number" min={1} max={1560} inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          </Field>
          <Field label={t("clock.from")}>
            <Input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} />
          </Field>
        </div>
        <Button type="submit" variant="primary" disabled={busy}>{t("clock.accept")}</Button>
        <p className="text-xs text-ink-muted">{t("clock.kept")} {t("clock.stored")}</p>
        {error != null && <ErrorNotice error={error} />}
      </form>
    </Needs>
  );
}

export function ClockPanel({ lineId, connectionId }: { lineId: string; connectionId: string }) {
  const { t } = useConnectT();
  const { clocks, reload } = useClocks({ lineId });
  const c = clocks.find((x) => x.connection_id === connectionId);
  if (!c) return null;
  const wrong = wrongText(c, t);
  return (
    <Card role="region" aria-label={t("clock.title")} data-testid="clock-panel" data-clock={c.verdict}>
      <CardHeader title={t("clock.title")} subtitle={t("clock.sub")} />
      <div className="space-y-3 px-4 py-3 text-sm text-ink">
        {(wrong.length ? wrong : [statusText(c, t)]).map((l) => <p key={l} className="break-words">{l}</p>)}
        <Correct key={c.correction?.accepted_at ?? "none"} c={c} onDone={reload} />
      </div>
    </Card>
  );
}
